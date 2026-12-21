"""Store an incoming message once, then start the async pipeline.

Order matters: the message is committed to PostgreSQL *before* the Celery task
is queued, so a crash between the two steps never loses a message (the worker
can always re-read it).
"""

from collections.abc import Callable

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from channel.adapters import Incoming
from channel.models import Message


def ingest(
    db: Session,
    item: Incoming,
    dispatch: Callable[[str], None],
    publish: Callable[[str, dict], None],
) -> tuple[Message, bool]:
    """Return (message, created). created=False when it was already stored."""
    existing = db.scalar(
        select(Message).where(Message.channel == item.channel, Message.external_id == item.external_id)
    )
    if existing:
        return existing, False

    msg = Message(
        channel=item.channel,
        external_id=item.external_id,
        conversation_id=item.conversation_id,
        contact_name=item.contact_name,
        handle=item.handle,
        subject=item.subject,
        text=item.text,
        received_at=item.received_at,
        raw=item.raw,
    )
    db.add(msg)
    try:
        db.commit()
    except IntegrityError:  # two pollers raced on the same message
        db.rollback()
        return db.scalar(
            select(Message).where(Message.channel == item.channel, Message.external_id == item.external_id)
        ), False

    publish("message.new", {"id": msg.id, "channel": msg.channel, "contactName": msg.contact_name})
    dispatch(msg.id)  # -> Celery: workflow.process_message
    return msg, True
