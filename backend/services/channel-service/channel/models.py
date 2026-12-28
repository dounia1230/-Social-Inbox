"""Tables owned by the channel-service (PostgreSQL schema `channel`).

- messages: every message received (or sent) on a channel, stored once.
- outbox: replies waiting to be sent. One row per approved draft, so a draft
  can never be sent twice, even if the approve request is repeated.
- cursors: where each poller stopped (Telegram update offset...).
"""

import uuid
from datetime import UTC, datetime

from common.db import make_base
from sqlalchemy import JSON, DateTime, ForeignKey, Integer, LargeBinary, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

SCHEMA = "channel"
Base = make_base(SCHEMA)


def _now() -> datetime:
    return datetime.now(UTC)


def new_message_id() -> str:
    return f"m_{uuid.uuid4().hex[:10]}"


class Message(Base):
    __tablename__ = "messages"
    # Idempotency: the same Telegram update or Gmail message is stored only once.
    __table_args__ = (UniqueConstraint("channel", "external_id", name="uq_channel_external"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_message_id)
    channel: Mapped[str] = mapped_column(String(16))
    external_id: Mapped[str] = mapped_column(String(255))
    conversation_id: Mapped[str] = mapped_column(String(255), index=True)
    direction: Mapped[str] = mapped_column(String(8), default="in")  # "in" | "out"
    contact_name: Mapped[str] = mapped_column(String(255), default="")
    handle: Mapped[str] = mapped_column(String(255), default="")  # @user, email address...
    subject: Mapped[str] = mapped_column(String(500), default="")
    text: Mapped[str] = mapped_column(Text)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    raw: Mapped[dict] = mapped_column(JSON, default=dict)  # what the channel needs to reply


class PendingDispatch(Base):
    __tablename__ = "pending_dispatch"

    message_id: Mapped[str] = mapped_column(ForeignKey("channel.messages.id"), primary_key=True)


class Attachment(Base):
    __tablename__ = "attachments"
    __table_args__ = (UniqueConstraint("message_id", "part_id", name="uq_attachment_part"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: uuid.uuid4().hex)
    message_id: Mapped[str] = mapped_column(ForeignKey("channel.messages.id"), index=True)
    part_id: Mapped[str] = mapped_column(String(255))
    provider_id: Mapped[str | None] = mapped_column(Text)
    filename: Mapped[str] = mapped_column(String(255))
    size: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    candidate_status: Mapped[str] = mapped_column(String(12), default="none")
    content: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)


class AttachmentText(Base):
    """The bounded page text of a clean attachment, including an empty result."""

    __tablename__ = "attachment_text"

    attachment_id: Mapped[str] = mapped_column(
        ForeignKey("channel.attachments.id", ondelete="CASCADE"), primary_key=True
    )
    pages: Mapped[list] = mapped_column(JSON)


class Outbox(Base):
    __tablename__ = "outbox"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    draft_id: Mapped[str] = mapped_column(String(64), unique=True)  # idempotency key
    message_id: Mapped[str] = mapped_column(String(32))
    text: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending|sent|failed
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(Text, default="")
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Cursor(Base):
    __tablename__ = "cursors"

    channel: Mapped[str] = mapped_column(String(16), primary_key=True)
    value: Mapped[str] = mapped_column(String(255), default="")
