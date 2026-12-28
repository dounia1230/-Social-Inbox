import base64
import hashlib
import json
import time
from contextlib import closing, nullcontext
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from channel.gmail_auth import SCOPES
from channel.gmail_oauth import Flow
from channel.main import create_app
from common.config import Settings
from fastapi.testclient import TestClient

from tests.stack import Stack

ADMIN_HEADERS = {"X-User-Role": "admin", "X-User-Id": "admin-1"}
START = "/internal/integrations/gmail/start"
COMPLETE = "/internal/integrations/gmail/complete"
ORIGIN = "http://localhost:3000"


class OAuthStore:
    def __init__(self):
        self.pending = {}

    def set(self, key, value, *, ex):
        assert ex == 600
        self.pending[key] = value

    def getdel(self, key):
        return self.pending.pop(key, None)

    def lock(self, *_args, **_kwargs):
        return nullcontext()


def oauth_settings(tmp_path):
    credentials_path = tmp_path / "credentials.json"
    credentials_path.write_text(json.dumps({"installed": {"client_id": "desktop-id", "client_secret": "fixture"}}))
    return Settings(
        database_url="sqlite://",
        internal_api_key="local-oauth-test",
        gmail_credentials_path=str(credentials_path),
        gmail_token_path=str(tmp_path / "legacy-token.json"),
        gmail_managed_token_path=str(tmp_path / "managed" / "token.json"),
    )


def test_local_gmail_oauth_binds_state_to_admin_and_refreshes_adapter(tmp_path, monkeypatch):
    settings = oauth_settings(tmp_path)
    app = create_app(settings, dispatch=lambda *_: None, publish=lambda *_: None)
    app.state.gmail_oauth_store = OAuthStore()
    mailbox = "first@example.com"
    monkeypatch.setattr("channel.gmail_oauth.mailbox_address", lambda _: mailbox)

    def exchange(flow, *, code, timeout):
        assert code == "test-code" and flow.redirect_uri == f"{ORIGIN}/"
        challenge = base64.urlsafe_b64encode(hashlib.sha256(flow.code_verifier.encode()).digest()).rstrip(b"=").decode()
        assert challenge == params["code_challenge"][0]
        flow.oauth2session.token = {
            "access_token": "fixture-token",
            "refresh_token": "fixture-refresh",
            "expires_at": time.time() + 3600,
            "scope": SCOPES,
        }

    monkeypatch.setattr(Flow, "fetch_token", exchange)
    with TestClient(app, headers={"X-Internal-Key": settings.internal_api_key}) as client:
        assert client.post(START, json={"origin": ORIGIN}).status_code == 403
        assert client.post(START, json={"origin": "https://example.com"}, headers=ADMIN_HEADERS).status_code == 422
        assert client.get("/internal/channels").json()[0]["status"] == "demo"
        url = client.post(START, json={"origin": ORIGIN}, headers=ADMIN_HEADERS).raise_for_status().json()["url"]
        params = parse_qs(urlsplit(url).query)
        assert params["redirect_uri"] == [f"{ORIGIN}/"]
        assert params["code_challenge_method"] == ["S256"]
        finish = {"code": "test-code", "state": params["state"][0]}
        other_admin = {**ADMIN_HEADERS, "X-User-Id": "admin-2"}
        assert client.post(COMPLETE, json=finish, headers=other_admin).status_code == 400
        assert client.post(COMPLETE, json=finish, headers=ADMIN_HEADERS).json() == {"account": "first@example.com"}
        row = client.get("/internal/channels").json()[0]
        assert (row["status"], row["account"]) == ("connected", "first@example.com")
        assert client.post(COMPLETE, json=finish, headers=ADMIN_HEADERS).status_code == 400

        mailbox = "other@example.com"
        url = client.post(START, json={"origin": ORIGIN}, headers=ADMIN_HEADERS).json()["url"]
        params = parse_qs(urlsplit(url).query)
        result = client.post(COMPLETE, json={**finish, "state": params["state"][0]}, headers=ADMIN_HEADERS)
        assert (result.status_code, result.json()["detail"]) == (409, "gmail_account_mismatch")
        assert json.loads(Path(settings.gmail_managed_token_path).read_text())["account"] == "first@example.com"


def test_gmail_oauth_gateway_rejects_agent_and_cancel_consumes_state(tmp_path):
    settings = oauth_settings(tmp_path)
    with closing(Stack()) as stack:
        channel_settings = stack.channel.app.state.settings
        stack.channel.app.state.settings = settings.model_copy(
            update={"internal_api_key": channel_settings.internal_api_key}
        )
        stack.channel.app.state.gmail_oauth_store = OAuthStore()
        path = "/integrations/gmail"
        assert stack.api("POST", f"{path}/start", json={"origin": ORIGIN}).status_code == 403
        url = stack.api("POST", f"{path}/start", role="admin", json={"origin": ORIGIN}).raise_for_status().json()["url"]
        state = parse_qs(urlsplit(url).query)["state"][0]
        denied = {"state": state, "error": "access_denied"}
        assert stack.api("POST", f"{path}/complete", json=denied).status_code == 403
        denied_response = stack.api("POST", f"{path}/complete", role="admin", json=denied)
        assert denied_response.json()["detail"] == "gmail_oauth_denied"
        repeated = stack.api("POST", f"{path}/complete", role="admin", json=denied)
        assert repeated.json()["detail"] == "gmail_oauth_expired"
        assert not Path(settings.gmail_managed_token_path).exists()
