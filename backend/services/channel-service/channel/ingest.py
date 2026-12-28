"""Store an incoming message once, then start the async pipeline.

The message and its pending dispatch are committed together. The poller retries
pending work when the broker or process fails between saving and queuing.
"""

from collections.abc import Callable

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from channel.adapters import Incoming, IncomingPDF
from channel.models import Attachment, Message, PendingDispatch


def pdf_scan_pending(message_id):
    return select(Attachment.id).where(Attachment.message_id == message_id, Attachment.status == "pending").exists()


def dispatch_pending(db: Session, msg: Message, dispatch, publish) -> None:
    pending = db.get(PendingDispatch, msg.id, with_for_update=True)
    if pending is None:
        return
    if db.scalar(select(pdf_scan_pending(msg.id))):
        db.commit()
        return
    dispatch(msg.id)
    db.delete(pending)
    db.commit()
    publish("message.new", {"id": msg.id, "channel": msg.channel, "contactName": msg.contact_name})


def retry_pending(db: Session, dispatch, publish) -> None:
    messages = db.scalars(
        select(Message).join(PendingDispatch).where(~pdf_scan_pending(Message.id)).order_by(Message.received_at).limit(50)
    ).all()
    for msg in messages:
        dispatch_pending(db, msg, dispatch, publish)


def store_pdfs(db: Session, message_id: str, attachments: list[IncomingPDF]) -> None:
    if not attachments:
        return
    known = set(db.scalars(select(Attachment.part_id).where(Attachment.message_id == message_id)))
    db.add_all(
        Attachment(
            message_id=message_id, part_id=pdf.part_id, provider_id=pdf.provider_id,
            filename=pdf.filename, size=pdf.size,
        )
        for pdf in attachments
        if pdf.part_id not in known
    )


def ingest(
    db: Session,
    item: Incoming,
    dispatch: Callable[[str], None],
    publish: Callable[[str, dict], None],
) -> tuple[Message, bool]:
    """Return (message, created). created=False when it was already stored."""
    lookup = (
        select(Message).where(Message.channel == item.channel, Message.external_id == item.external_id)
        .with_for_update()
    )
    existing = db.scalar(lookup)
    if existing:
        store_pdfs(db, existing.id, item.attachments)
        db.commit()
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
        store_pdfs(db, msg.id, item.attachments)
        db.commit()
    except IntegrityError:  # two pollers raced on the same message
        db.rollback()
        existing = db.scalar(lookup)
        if existing is None:
            raise
        store_pdfs(db, existing.id, item.attachments)
        db.commit()
        dispatch_pending(db, existing, dispatch, publish)
        return existing, False

    dispatch_pending(db, msg, dispatch, publish)
    return msg, True
