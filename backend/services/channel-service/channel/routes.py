"""Internal routes of the channel-service (called by the worker and the gateway)."""

import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from common.schemas import CamelModel
from common.service import get_db, require_internal_key
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from channel.adapters import FakeAdapter, GmailAdapter, Incoming
from channel.ingest import ingest
from channel.models import Attachment, Message, Outbox

router = APIRouter(prefix="/internal", dependencies=[Depends(require_internal_key)])


class MessageOut(CamelModel):
    id: str
    channel: str
    conversation_id: str
    contact_name: str
    handle: str
    subject: str
    text: str
    received_at: datetime


class SendRequest(CamelModel):
    draft_id: str
    message_id: str
    text: str


class SendResult(CamelModel):
    status: str  # "sent" | "failed"
    sent_at: datetime | None = None
    error: str = ""


class FakeIncoming(CamelModel):
    channel: str = "telegram"
    contact_name: str = "Client Démo"
    handle: str = "@demo"
    text: str
    conversation_id: str | None = None


class AttachmentInfo(CamelModel):
    id: str
    filename: str
    size: int
    status: str
    candidate_status: str


class CandidateDecision(CamelModel):
    status: Literal["confirmed", "dismissed"]


@router.get("/messages/{message_id}", response_model=MessageOut)
def get_message(message_id: str, db: Session = Depends(get_db)):
    msg = db.get(Message, message_id)
    if msg is None:
        raise HTTPException(404, "not_found")
    return MessageOut.model_validate(msg)


@router.get("/messages/{message_id}/attachments", response_model=list[AttachmentInfo])
def message_attachments(message_id: str, db: Session = Depends(get_db)):
    return db.scalars(select(Attachment).where(Attachment.message_id == message_id).order_by(Attachment.filename)).all()


@router.post("/attachment-counts")
def attachment_counts(message_ids: list[str], db: Session = Depends(get_db)):
    rows = db.execute(
        select(Attachment.message_id, func.count()).where(Attachment.message_id.in_(message_ids))
        .group_by(Attachment.message_id)
    )
    return {message_id: count for message_id, count in rows}


@router.get("/attachments/{attachment_id}/download")
def download_attachment(attachment_id: str, db: Session = Depends(get_db)):
    attachment = db.get(Attachment, attachment_id)
    if attachment is None or attachment.status != "ready" or attachment.content is None:
        raise HTTPException(404, "not_found")
    return Response(
        attachment.content, media_type="application/pdf",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(attachment.filename, safe='')}",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@router.get("/candidates")
def candidates(db: Session = Depends(get_db)):
    rows = db.execute(
        select(Attachment, Message).join(Message).where(
            Attachment.status == "ready", Attachment.candidate_status.in_(("suggested", "confirmed"))
        ).order_by(Message.received_at.desc(), Attachment.id)
    )
    return [
        {
            **AttachmentInfo.model_validate(attachment).model_dump(by_alias=True),
            "messageId": message.id,
            "contactName": message.contact_name,
            "subject": message.subject,
            "receivedAt": message.received_at.isoformat(),
        }
        for attachment, message in rows
    ]


@router.put("/attachments/{attachment_id}/candidate", response_model=AttachmentInfo)
def review_candidate(
    attachment_id: str, body: CandidateDecision, request: Request, db: Session = Depends(get_db)
):
    attachment = db.get(Attachment, attachment_id, with_for_update=True)
    if attachment is None:
        raise HTTPException(404, "not_found")
    if attachment.status != "ready":
        raise HTTPException(409, "invalid_state")
    attachment.candidate_status = body.status
    db.commit()
    request.app.state.publish("attachment.updated", {"messageId": attachment.message_id})
    return attachment


@router.post("/send", response_model=SendResult)
def send(body: SendRequest, request: Request, db: Session = Depends(get_db)):
    """Send an approved reply on the message's original channel (rule F-12).

    The outbox row is keyed by draft id: calling this twice for the same draft
    returns the first result and never sends twice.
    """
    existing = db.scalar(select(Outbox).where(Outbox.draft_id == body.draft_id))
    if existing and existing.status == "sent":
        return SendResult(status="sent", sent_at=existing.sent_at)

    msg = db.get(Message, body.message_id)
    if msg is None:
        raise HTTPException(404, "not_found")
    row = existing or Outbox(draft_id=body.draft_id, message_id=msg.id, text=body.text)
    db.add(row)
    row.attempts = (row.attempts or 0) + 1

    adapter = request.app.state.adapters.get(msg.channel)
    try:
        if adapter is None:
            raise RuntimeError(f"channel {msg.channel} not connected")
        adapter.send(msg.raw, body.text, msg.subject)
        row.status, row.sent_at, row.error = "sent", datetime.now(UTC), ""
        # Keep the reply in the conversation history.
        db.add(
            Message(
                channel=msg.channel,
                external_id=f"out:{body.draft_id}",
                conversation_id=msg.conversation_id,
                direction="out",
                contact_name=msg.contact_name,
                handle=msg.handle,
                text=body.text,
                raw={},
            )
        )
    except Exception as exc:
        row.status, row.error = "failed", str(exc)[:500]
    db.commit()
    return SendResult(status=row.status, sent_at=row.sent_at, error=row.error)


@router.get("/channels")
def channels(request: Request, db: Session = Depends(get_db)) -> list[dict]:
    """State of each channel for the 'Canaux et équipe' screen (GET /channels)."""
    s = request.app.state.settings
    adapters = request.app.state.adapters
    last = dict(
        db.execute(
            select(Message.channel, func.max(Message.received_at))
            .where(Message.direction == "in")
            .group_by(Message.channel)
        ).all()
    )

    def iso(channel: str):
        value = last.get(channel)
        return value.isoformat() if value else None

    def status_of(channel: str) -> str:
        adapter = adapters.get(channel)
        if isinstance(adapter, FakeAdapter):
            return "demo"
        if adapter is None:
            return "disconnected"
        return "connected"

    email_details = ["Autorisation OAuth Gmail requise."]
    if isinstance(adapters.get("email"), GmailAdapter):
        email_details = ["Les messages importés restent non lus et reçoivent le libellé SocialInboxImported."]
    elif Path(s.gmail_token_path).exists():
        email_details = ["Impossible de charger le jeton Gmail. Relancez l’autorisation OAuth."]
    tg_details = [] if s.telegram_bot_token else ["Mode démo : TELEGRAM_BOT_TOKEN absent du .env"]
    return [
        {
            "id": "ch_email",
            "type": "email",
            "provider": "Gmail API",
            "status": status_of("email"),
            "account": s.gmail_account or "Gmail",
            "lastMessageAt": iso("email"),
            "details": email_details,
        },
        {
            "id": "ch_telegram",
            "type": "telegram",
            "provider": "Telegram Bot API",
            "status": status_of("telegram"),
            "account": "Bot Telegram",
            "lastMessageAt": iso("telegram"),
            "details": tg_details,
        },
        {
            "id": "ch_whatsapp",
            "type": "whatsapp",
            "provider": "WhatsApp Cloud API",
            "status": "action_required",
            "account": "—",
            "lastMessageAt": None,
            "details": ["Hors périmètre du 30 décembre (accès Meta)"],
        },
        {
            "id": "ch_facebook",
            "type": "facebook",
            "provider": "Messenger Platform",
            "status": "action_required",
            "account": "Page Boutique",
            "lastMessageAt": None,
            "details": ["App Review Meta en attente"],
        },
    ]


@router.post("/channels/{channel_id}/test")
def test_channel(channel_id: str, request: Request) -> dict:
    channel = {"ch_email": "email", "ch_telegram": "telegram"}.get(channel_id)
    adapter = request.app.state.adapters.get(channel) if channel else None
    if adapter is None or isinstance(adapter, FakeAdapter):
        return {"ok": False, "latencyMs": 0}
    start = time.perf_counter()
    try:
        account = adapter.test()
    except Exception:
        return {"ok": False, "latencyMs": round((time.perf_counter() - start) * 1000)}
    return {"ok": True, "latencyMs": round((time.perf_counter() - start) * 1000), "account": account}


@router.post("/fake/incoming", response_model=MessageOut)
def fake_incoming(body: FakeIncoming, request: Request, db: Session = Depends(get_db)):
    """Inject a message as if it came from a channel (demo + integration tests)."""
    if not request.app.state.settings.fake_channel_enabled:
        raise HTTPException(404, "not_found")
    adapter = request.app.state.adapters.get(body.channel)
    raw = {"chat_id": body.handle} if isinstance(adapter, FakeAdapter) else {}
    item = Incoming(
        channel=body.channel,
        external_id=f"fake:{uuid.uuid4().hex}",
        conversation_id=body.conversation_id or f"fake:{body.handle}",
        contact_name=body.contact_name,
        handle=body.handle,
        text=body.text,
        raw=raw,
    )
    msg, _ = ingest(db, item, request.app.state.dispatch, request.app.state.publish)
    return MessageOut.model_validate(msg)
