"""Connect the local Gmail mailbox with Google's desktop OAuth flow."""

import json
import re
import secrets
from pathlib import Path
from tempfile import NamedTemporaryFile

import httplib2
import httpx
from common.roles import Role
from common.schemas import CamelModel
from common.service import require_internal_key
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from google.auth.exceptions import GoogleAuthError
from google.oauth2.credentials import Credentials
from google_auth_httplib2 import Request as GoogleRequest
from google_auth_oauthlib.flow import Flow
from oauthlib.oauth2 import OAuth2Error
from pydantic import Field
from redis.exceptions import RedisError
from requests.exceptions import RequestException

from channel.adapters import gmail_token_file
from channel.gmail_auth import SCOPES

router = APIRouter(prefix="/internal/integrations/gmail", dependencies=[Depends(require_internal_key)])
AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
PROFILE_ENDPOINT = "https://gmail.googleapis.com/gmail/v1/users/me/profile"
GOOGLE_TIMEOUT = 7


class OAuthStart(CamelModel):
    origin: str = Field(max_length=100)


class OAuthComplete(CamelModel):
    state: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")
    code: str | None = Field(default=None, max_length=2048)
    error: str | None = Field(default=None, max_length=200)


def admin_actor(x_user_id: str = Header(""), x_user_role: str = Header("")) -> str:
    if not x_user_id or x_user_role != Role.ADMIN:
        raise HTTPException(403, "forbidden")
    return x_user_id


def loopback_redirect(origin: str) -> str:
    match = re.fullmatch(r"http://(?:localhost|127\.0\.0\.1)(?::(\d{1,5}))?", origin)
    if not match or (match[1] and not 1 <= int(match[1]) <= 65535):
        raise HTTPException(422, "gmail_local_origin_required")
    return f"{origin}/"


def desktop_config(path: str) -> dict:
    try:
        installed = json.loads(Path(path).read_text(encoding="utf-8")).get("installed")
        if not all(isinstance(value, str) and value for value in (installed["client_id"], installed["client_secret"])):
            raise ValueError("Incomplete OAuth client")
        return {
            "installed": {
                "client_id": installed["client_id"],
                "client_secret": installed["client_secret"],
                "auth_uri": AUTH_ENDPOINT,
                "token_uri": TOKEN_ENDPOINT,
            }
        }
    except FileNotFoundError:
        raise HTTPException(503, "gmail_not_configured") from None
    except (OSError, ValueError, AttributeError, KeyError, TypeError):
        raise HTTPException(503, "gmail_desktop_credentials_required") from None


def mailbox_address(credentials: Credentials) -> str:
    if not credentials.valid:
        credentials.refresh(GoogleRequest(httplib2.Http(timeout=GOOGLE_TIMEOUT)))
    reply = httpx.get(
        PROFILE_ENDPOINT, headers={"Authorization": f"Bearer {credentials.token}"}, timeout=GOOGLE_TIMEOUT
    )
    account = reply.raise_for_status().json()["emailAddress"].strip().lower()
    if not account:
        raise ValueError("Incomplete Gmail profile")
    return account


def save_token(path: Path, credentials: Credentials, account: str) -> None:
    data = json.loads(credentials.to_json())
    data["account"] = account
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        try:
            json.dump(data, file)
            file.close()
            temporary.replace(path)
        finally:
            file.close()
            temporary.unlink(missing_ok=True)


def oauth_key(actor: str, state: str) -> str:
    return f"social-inbox:gmail:oauth:{actor}:{state}"


@router.post("/start")
def start(body: OAuthStart, request: Request, actor: str = Depends(admin_actor)) -> dict:
    settings = request.app.state.settings
    redirect = loopback_redirect(body.origin)
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    flow = Flow.from_client_config(
        desktop_config(settings.gmail_credentials_path), SCOPES, redirect_uri=redirect, code_verifier=verifier
    )
    options = (
        {"login_hint": settings.gmail_account, "prompt": "consent"}
        if settings.gmail_account
        else {"prompt": "select_account consent"}
    )
    url, _ = flow.authorization_url(state=state, access_type="offline", **options)
    try:
        request.app.state.gmail_oauth_store.set(
            oauth_key(actor, state), json.dumps({"redirect": redirect, "verifier": verifier}), ex=600
        )
    except RedisError:
        raise HTTPException(503, "service_unavailable") from None
    return {"url": url}


@router.post("/complete")
def complete(body: OAuthComplete, request: Request, actor: str = Depends(admin_actor)) -> dict:
    settings = request.app.state.settings
    store = request.app.state.gmail_oauth_store
    try:
        pending = store.getdel(oauth_key(actor, body.state))
    except RedisError:
        raise HTTPException(503, "service_unavailable") from None
    if pending is None:
        raise HTTPException(400, "gmail_oauth_expired")
    if body.error or not body.code:
        raise HTTPException(400, "gmail_oauth_denied")

    saved = json.loads(pending)
    flow = Flow.from_client_config(
        desktop_config(settings.gmail_credentials_path),
        SCOPES,
        redirect_uri=saved["redirect"],
        code_verifier=saved["verifier"],
        state=body.state,
    )
    try:
        flow.fetch_token(code=body.code, timeout=GOOGLE_TIMEOUT)
        credentials = flow.credentials
        if not credentials.refresh_token:
            raise HTTPException(422, "gmail_refresh_required")
        if credentials.granted_scopes is not None and not set(SCOPES).issubset(credentials.granted_scopes):
            raise HTTPException(422, "gmail_scope")
        account = mailbox_address(credentials)
    except (
        OAuth2Error,
        RequestException,
        GoogleAuthError,
        httplib2.HttpLib2Error,
        httpx.HTTPError,
        KeyError,
        ValueError,
        Warning,
    ):
        raise HTTPException(502, "gmail_oauth_failed") from None

    try:
        with store.lock("social-inbox:gmail:mailbox", timeout=35, blocking_timeout=3):
            expected = settings.gmail_account.strip().lower()
            current_path = gmail_token_file(settings)
            if current_path.is_file():
                try:
                    current = Credentials.from_authorized_user_file(str(current_path))
                    previous = current.account or mailbox_address(current)
                except (OSError, ValueError, GoogleAuthError, httplib2.HttpLib2Error, httpx.HTTPError, KeyError):
                    raise HTTPException(409, "gmail_mailbox_unknown") from None
                if account != previous.lower():
                    raise HTTPException(409, "gmail_account_mismatch")
            if expected and account != expected:
                raise HTTPException(409, "gmail_account_mismatch")
            save_token(Path(settings.gmail_managed_token_path), credentials, account)
    except (OSError, RedisError):
        raise HTTPException(503, "service_unavailable") from None
    return {"account": account}
