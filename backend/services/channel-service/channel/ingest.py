"""Store an incoming message once, then start the async pipeline.

The message and its pending dispatch are committed together. The poller retries
pending work when the broker or process fails between saving and queuing.
"""

from collections.abc import Callable

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from channel.adapters import Incoming
from channel.models import Message, PendingDispatch


def dispatch_pending(db: Session, msg: Message, dispatch, publish) -> None:
    pending = db.get(PendingDispatch, msg.id, with_for_update=True)
    if pending is None:
        return
    dispatch(msg.id)
    db.delete(pending)
    db.commit()
    publish("message.new", {"id": msg.id, "channel": msg.channel, "contactName": msg.contact_name})


def retry_pending(db: Session, dispatch, publish) -> None:
    messages = db.scalars(select(Message).join(PendingDispatch).order_by(Message.received_at).limit(50)).all()
    for msg in messages:
        dispatch_pending(db, msg, dispatch, publish)


def ingest(
    db: Session,
    item: Incoming,
    dispatch: Callable[[str], None],
    publish: Callable[[str, dict], None],
) -> tuple[Message, bool]:
    """Return (message, created). created=False when it was already stored."""
    lookup = select(Message).where(Message.channel == item.channel, Message.external_id == item.external_id)
    existing = db.scalar(lookup)
    if existing:
        dispatch_pending(db, existing, dispatch, publish)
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
        db.flush()
        db.add(PendingDispatch(message_id=msg.id))
        db.commit()
    except IntegrityError:  # two pollers raced on the same message
        db.rollback()
        existing = db.scalar(lookup)
        if existing is None:
            raise
        dispatch_pending(db, existing, dispatch, publish)
        return existing, False

    dispatch_pending(db, msg, dispatch, publish)
    return msg, True
