"""Routes of the API contract, routed to the right service.

The gateway does three things here and nothing more:
1. authenticate (JWT) and load the user from its own database;
2. forward the request to the service that owns the data, with the user's
   id and role in internal headers + the internal key;
3. return the service's answer (or its error: 403, 404, 409...) unchanged.
"""

import asyncio
import json
import secrets
from uuid import UUID

import httpx
from common.events import EVENTS_CHANNEL
from common.roles import CAN_VALIDATE_LABEL, Role
from common.security import InvalidToken, hash_password
from fastapi import APIRouter, Body, Depends, HTTPException, Request
from fastapi.responses import Response, StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from gateway.auth import user_from_token
from gateway.deps import get_current_user, get_db, require_role
from gateway.models import User

router = APIRouter(dependencies=[Depends(get_current_user)])
admin = require_role(Role.ADMIN)


def service_response(
    request: Request,
    service: str,
    method: str,
    path: str,
    user: User | None = None,
    params: dict | None = None,
    body: dict | list[str] | None = None,
) -> httpx.Response:
    client: httpx.Client = request.app.state.services[service]
    headers = {"X-User-Id": user.id, "X-User-Role": user.role, "X-User-Name": user.name} if user else {}
    params = {k: v for k, v in (params or {}).items() if v not in (None, "")}
    try:
        r = client.request(method, path, params=params, json=body, headers=headers)
    except httpx.HTTPError:
        raise HTTPException(503, "service_unavailable") from None
    if r.status_code >= 400:
        try:
            detail = r.json().get("detail", "error")
        except ValueError:
            detail = "error"
        raise HTTPException(r.status_code, detail)
    return r


def call(
    request: Request,
    service: str,
    method: str,
    path: str,
    user: User | None = None,
    params: dict | None = None,
    body: dict | None = None,
):
    return service_response(request, service, method, path, user, params, body).json()


# ============================================================================ menu + inbox
@router.get("/counters", tags=["inbox"])
def counters(request: Request):
    out = call(request, "workflow", "GET", "/internal/counters")
    try:
        channels = call(request, "channel", "GET", "/internal/channels")
        out["channelsOnline"] = sum(c["status"] == "connected" for c in channels)
    except HTTPException:
        out["channelsOnline"] = 0
    return out


@router.get("/messages", tags=["inbox"])
def list_messages(
    request: Request, filter: str = "", category: str = "", q: str = "", page: int = 1, pageSize: int = 20,
    user: User = Depends(get_current_user),
):
    result = call(
        request,
        "workflow",
        "GET",
        "/internal/messages",
        params={"filter": filter, "category": category, "q": q, "page": page, "pageSize": pageSize},
    )
    email_ids = [item["id"] for item in result["items"] if item["channel"] == "email"]
    if user.role == Role.ADMIN and email_ids:
        try:
            counts = service_response(request, "channel", "POST", "/internal/attachment-counts", body=email_ids).json()
        except HTTPException:
            return result
        for item in result["items"]:
            item["attachmentsCount"] = counts.get(item["id"], 0)
    return result


@router.get("/messages/{message_id}", tags=["inbox"])
def message_detail(message_id: str, request: Request, user: User = Depends(get_current_user)):
    message = call(request, "workflow", "GET", f"/internal/messages/{message_id}", user)
    if user.role == Role.ADMIN and message["channel"] == "email":
        try:
            message["attachments"] = call(request, "channel", "GET", f"/internal/messages/{message_id}/attachments")
        except HTTPException:
            message["attachmentsUnavailable"] = True
    return message


@router.put("/drafts/{draft_id}", tags=["validation"])
def edit_draft(
    draft_id: str,
    request: Request,
    body: dict = Body(..., examples=[{"text": "Bonjour Sara, …"}]),
    user: User = Depends(get_current_user),
):
    return call(request, "workflow", "PUT", f"/internal/drafts/{draft_id}", user, body=body)


@router.post("/messages/{message_id}/draft/regenerate", tags=["validation"])
def regenerate(
    message_id: str,
    request: Request,
    body: dict = Body(default={}, examples=[{"instruction": "Proposer un remplacement"}]),
    user: User = Depends(get_current_user),
):
    return call(request, "workflow", "POST", f"/internal/messages/{message_id}/draft/regenerate", user, body=body)


@router.post("/drafts/{draft_id}/approve", tags=["validation"])
def approve(draft_id: str, request: Request, user: User = Depends(get_current_user)):
    """Approve and send. 403 forbidden_risk_level if the role is not enough (checked server-side)."""
    return call(request, "workflow", "POST", f"/internal/drafts/{draft_id}/approve", user)


@router.post("/drafts/{draft_id}/reject", tags=["validation"])
def reject(
    draft_id: str,
    request: Request,
    body: dict = Body(default={}, examples=[{"reason": "Information incorrecte"}]),
    user: User = Depends(get_current_user),
):
    return call(request, "workflow", "POST", f"/internal/drafts/{draft_id}/reject", user, body=body)


@router.post("/messages/{message_id}/reply", tags=["validation"])
def manual_reply(
    message_id: str,
    request: Request,
    body: dict = Body(..., examples=[{"text": "Bonjour…"}]),
    user: User = Depends(get_current_user),
):
    return call(request, "workflow", "POST", f"/internal/messages/{message_id}/reply", user, body=body)


@router.post("/messages/{message_id}/assign", tags=["validation"])
def assign(
    message_id: str,
    request: Request,
    body: dict = Body(..., examples=[{"userId": "u_123"}]),
    user: User = Depends(get_current_user),
):
    return call(request, "workflow", "POST", f"/internal/messages/{message_id}/assign", user, body=body)


@router.post("/messages/{message_id}/escalate", tags=["validation"])
def escalate(message_id: str, request: Request, user: User = Depends(get_current_user)):
    return call(request, "workflow", "POST", f"/internal/messages/{message_id}/escalate", user)


@router.get("/messages/{message_id}/conversation", tags=["inbox"])
def conversation(message_id: str, request: Request, user: User = Depends(get_current_user)):
    return call(request, "workflow", "GET", f"/internal/messages/{message_id}/conversation", user)


@router.get("/reclassify", tags=["categories"])
def to_reclassify(request: Request, maxConfidence: float = 0.8):
    return call(request, "workflow", "GET", "/internal/reclassify", params={"maxConfidence": maxConfidence})


@router.post("/messages/{message_id}/category", tags=["categories"])
def change_category(
    message_id: str,
    request: Request,
    user: User = Depends(get_current_user),
    body: dict = Body(..., examples=[{"category": "facture"}]),
):
    return call(request, "workflow", "POST", f"/internal/messages/{message_id}/category", user, body=body)


@router.get("/attachments/{attachment_id}/download", tags=["inbox"], dependencies=[Depends(admin)])
def download_attachment(attachment_id: UUID, request: Request):
    path = f"/internal/attachments/{attachment_id.hex}/download"
    upstream = service_response(request, "channel", "GET", path)
    return Response(
        upstream.content, media_type="application/pdf",
        headers={name: upstream.headers[name] for name in (
            "Content-Disposition", "X-Content-Type-Options", "Cache-Control"
        )},
    )


@router.get("/candidates", tags=["candidates"], dependencies=[Depends(admin)])
def candidates(request: Request):
    return call(request, "channel", "GET", "/internal/candidates")


@router.put("/attachments/{attachment_id}/candidate", tags=["candidates"], dependencies=[Depends(admin)])
def review_candidate(attachment_id: UUID, request: Request, body: dict = Body(...)):
    return call(request, "channel", "PUT", f"/internal/attachments/{attachment_id.hex}/candidate", body=body)


@router.get("/categories", tags=["inbox"])
def categories(request: Request):
    return call(request, "workflow", "GET", "/internal/categories")


# ============================================================================ risk
RISK_POLICIES = [
    {
        "level": "low",
        "examples": "Horaires, adresse, remerciement.",
        "validator": "agent",
        "autoSend": False,
        "targetMinutes": 1440,
        "alerts": [],
    },
    {
        "level": "medium",
        "examples": "Facture, commande, devis.",
        "validator": "agent",
        "autoSend": False,
        "targetMinutes": 240,
        "alerts": [],
    },
    {
        "level": "high",
        "examples": "Réclamation, remboursement.",
        "validator": "agent",
        "autoSend": False,
        "targetMinutes": 60,
        "alerts": ["notification"],
    },
    {
        "level": "critical",
        "examples": "Avocat, mise en demeure, presse, sécurité, fuite de données.",
        "validator": "admin",
        "autoSend": False,
        "targetMinutes": 15,
        "alerts": ["notification", "email"],
    },
]


@router.get("/risk/policies", tags=["risk"])
def risk_policies():
    return RISK_POLICIES


@router.get("/risk/rules", tags=["risk"])
def risk_rules(request: Request):
    return call(request, "workflow", "GET", "/internal/risk/rules")


@router.post("/risk/rules", tags=["risk"])
def add_risk_rule(
    request: Request,
    user: User = Depends(admin),
    body: dict = Body(..., examples=[{"kind": "keywords", "value": "huissier, avocat", "forcedLevel": "critical"}]),
):
    return call(request, "workflow", "POST", "/internal/risk/rules", user, body=body)


@router.patch("/risk/rules/{rule_id}", tags=["risk"])
def toggle_risk_rule(
    rule_id: str, request: Request, user: User = Depends(admin), body: dict = Body(..., examples=[{"active": False}])
):
    return call(request, "workflow", "PATCH", f"/internal/risk/rules/{rule_id}", user, body=body)


@router.get("/risk/stats", tags=["risk"])
def risk_stats(request: Request, days: int = 7):
    return call(request, "workflow", "GET", "/internal/risk/stats", params={"days": days})


# ============================================================================ spam
@router.get("/spam/summary", tags=["spam"])
def spam_summary(request: Request):
    return call(request, "workflow", "GET", "/internal/spam/summary")


@router.get("/spam/messages", tags=["spam"])
def spam_messages(request: Request, tab: str = "suspect", page: int = 1, pageSize: int = 20):
    return call(
        request, "workflow", "GET", "/internal/spam/messages", params={"tab": tab, "page": page, "pageSize": pageSize}
    )


@router.post("/spam/messages/{message_id}/not-spam", tags=["spam"])
def not_spam(message_id: str, request: Request, user: User = Depends(get_current_user)):
    return call(request, "workflow", "POST", f"/internal/spam/messages/{message_id}/not-spam", user)


@router.post("/spam/messages/{message_id}/block", tags=["spam"])
def block(message_id: str, request: Request, user: User = Depends(get_current_user)):
    return call(request, "workflow", "POST", f"/internal/spam/messages/{message_id}/block", user)


@router.get("/blocklist", tags=["spam"])
def blocklist(request: Request):
    return call(request, "workflow", "GET", "/internal/blocklist")


@router.post("/blocklist", tags=["spam"])
def add_blocklist(
    request: Request,
    user: User = Depends(get_current_user),
    body: dict = Body(..., examples=[{"value": "xyz-mail.biz", "type": "domain"}]),
):
    return call(request, "workflow", "POST", "/internal/blocklist", user, body=body)


@router.delete("/blocklist/{entry_id}", tags=["spam"])
def delete_blocklist(entry_id: int, request: Request, user: User = Depends(get_current_user)):
    return call(request, "workflow", "DELETE", f"/internal/blocklist/{entry_id}", user)


@router.get("/allowlist/count", tags=["spam"])
def allowlist_count(request: Request):
    return call(request, "workflow", "GET", "/internal/allowlist/count")


@router.get("/spam/settings", tags=["spam"])
def spam_settings(request: Request):
    return call(request, "workflow", "GET", "/internal/spam/settings")


@router.put("/spam/settings", tags=["spam"])
def put_spam_settings(
    request: Request,
    user: User = Depends(admin),
    body: dict = Body(
        ...,
        examples=[
            {"deleteAfter30Days": True, "neverReplyNoreply": True, "blockExecutables": True, "alertOnBurst": False}
        ],
    ),
):
    return call(request, "workflow", "PUT", "/internal/spam/settings", user, body=body)


# ============================================================================ stats, channels, team
@router.get("/stats", tags=["stats"])
def stats(request: Request, days: int = 7):
    return call(request, "dashboard", "GET", "/internal/stats", params={"days": days})


@router.get("/channels", tags=["channels"])
def channels(request: Request):
    return call(request, "channel", "GET", "/internal/channels")


@router.post("/channels/{channel_id}/test", tags=["channels"])
def test_channel(channel_id: str, request: Request, user: User = Depends(admin)):
    return call(request, "channel", "POST", f"/internal/channels/{channel_id}/test")


@router.post("/integrations/gmail/start", tags=["channels"])
def start_gmail(request: Request, body: dict, user: User = Depends(admin)):
    return call(request, "channel", "POST", "/internal/integrations/gmail/start", user, body=body)


@router.post("/integrations/gmail/complete", tags=["channels"])
def complete_gmail(request: Request, body: dict, user: User = Depends(admin)):
    return call(request, "channel", "POST", "/internal/integrations/gmail/complete", user, body=body)


def team_row(u: User) -> dict:
    return {
        "id": u.id,
        "name": u.name,
        "email": u.email,
        "role": u.role,
        "canValidate": CAN_VALIDATE_LABEL[Role(u.role)],
    }


@router.get("/team", tags=["team"])
def team(db: Session = Depends(get_db)):
    return [team_row(u) for u in db.scalars(select(User).where(User.is_active).order_by(User.created_at))]


@router.post("/team/invite", tags=["team"])
def invite(
    user: User = Depends(admin),
    db: Session = Depends(get_db),
    body: dict = Body(..., examples=[{"name": "Ali B.", "email": "ali@boutique.ma", "role": "agent"}]),
):
    """Create a member with a temporary password, shown once."""
    email = str(body.get("email", "")).lower().strip()
    if not email or db.scalar(select(User).where(User.email == email)):
        raise HTTPException(409, "invalid_state")
    password = secrets.token_urlsafe(9)
    member = User(
        email=email,
        name=body.get("name") or email,
        role=Role(body.get("role", "agent")).value,
        password_hash=hash_password(password),
    )
    db.add(member)
    db.commit()
    return {**team_row(member), "temporaryPassword": password}


@router.get("/validation-rules", tags=["team"])
def validation_rules():
    return [
        {
            "level": p["level"],
            "validator": p["validator"],
            "autoSend": p["autoSend"],
            "targetMinutes": p["targetMinutes"],
        }
        for p in RISK_POLICIES
    ]


# ============================================================================ demo + MLOps helpers (admin)
@router.post("/dev/fake-message", tags=["demo"])
def fake_message(
    request: Request,
    user: User = Depends(admin),
    body: dict = Body(
        ...,
        examples=[
            {
                "channel": "telegram",
                "contactName": "Sara Benali",
                "handle": "@sara",
                "text": "Bonjour, ma commande #4821 est arrivée endommagée, je demande un remboursement.",
            }
        ],
    ),
):
    """Inject a message through the fake channel (demo without Telegram/Gmail accounts)."""
    return call(request, "channel", "POST", "/internal/fake/incoming", body=body)


@router.get("/ops/predictions", tags=["demo"])
def predictions(request: Request, limit: int = 20, user: User = Depends(admin)):
    """Prediction log: date, model version, input hash, output (scenario 5)."""
    return call(request, "ml", "GET", "/predictions", params={"limit": limit})


@router.get("/ops/audit", tags=["demo"])
def audit(request: Request, messageId: str = "", user: User = Depends(admin)):
    return call(request, "workflow", "GET", "/internal/audit", params={"messageId": messageId})


@router.get("/ops/export", tags=["demo"])
def export(request: Request, days: int = 7, user: User = Depends(admin)):
    """This week's messages, predictions and human corrections (monitoring/drift.py)."""
    return call(request, "workflow", "GET", "/internal/export", params={"days": days})


# ============================================================================ real time (SSE)
events_router = APIRouter()  # no Depends: EventSource can't send headers, the token is in the URL


@events_router.get("/events", tags=["inbox"])
async def events(request: Request, token: str = ""):
    s = request.app.state.settings
    with request.app.state.session_factory() as db:
        try:
            user_from_token(token, s, db, request.app.state.keycloak)
        except InvalidToken:
            raise HTTPException(401, "not_authenticated") from None

    async def stream():
        import redis.asyncio as aioredis

        client = aioredis.from_url(s.redis_url)
        pubsub = client.pubsub()
        await pubsub.subscribe(EVENTS_CHANNEL)
        yield ": connected\n\n"
        try:
            while not await request.is_disconnected():
                msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=15)
                if msg is None:
                    yield ": keep-alive\n\n"  # keeps proxies from closing the connection
                    continue
                ev = json.loads(msg["data"])
                yield f"event: {ev['event']}\ndata: {json.dumps(ev['data'])}\n\n"
        except asyncio.CancelledError:
            pass
        finally:
            await pubsub.aclose()
            await client.aclose()

    return StreamingResponse(
        stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    )
