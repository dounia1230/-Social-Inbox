"""Tables owned by the workflow-service (PostgreSQL schema `workflow`).

The workflow-service keeps its own copy (snapshot) of what it needs from each
message, so it never reads the channel-service's tables.
"""

import uuid
from datetime import UTC, datetime

from common.db import make_base
from common.pdf_context import PDF_SOURCE_PREFIX
from sqlalchemy import JSON, Boolean, DateTime, Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

SCHEMA = "workflow"
Base = make_base(SCHEMA)


def now() -> datetime:
    return datetime.now(UTC)


class MessageState(Base):
    __tablename__ = "message_states"

    message_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    # Snapshot from the channel-service
    channel: Mapped[str] = mapped_column(String(16))
    conversation_id: Mapped[str] = mapped_column(String(255), index=True)
    contact_name: Mapped[str] = mapped_column(String(255), default="")
    handle: Mapped[str] = mapped_column(String(255), default="")
    subject: Mapped[str] = mapped_column(String(500), default="")
    text: Mapped[str] = mapped_column(Text)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    language: Mapped[str] = mapped_column(String(4), default="fr")
    # Workflow
    status: Mapped[str] = mapped_column(String(16), default="analyzing", index=True)
    analysis_state: Mapped[str] = mapped_column(String(8), default="pending")  # pending | done
    assigned_to: Mapped[str | None] = mapped_column(String(32), nullable=True)
    escalated: Mapped[bool] = mapped_column(Boolean, default=False)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Analysis (ML + rules)
    spam_verdict: Mapped[str] = mapped_column(String(16), default="clean")
    spam_score: Mapped[int] = mapped_column(Integer, default=0)
    spam_reason: Mapped[str] = mapped_column(String(255), default="")
    category: Mapped[str] = mapped_column(String(16), default="question")
    category_confidence: Mapped[float] = mapped_column(Float, default=0.0)
    risk_level: Mapped[str] = mapped_column(String(10), default="low")
    risk_score: Mapped[int] = mapped_column(Integer, default=0)
    risk_reasons: Mapped[list] = mapped_column(JSON, default=list)
    risk_alert: Mapped[str | None] = mapped_column(String(255), nullable=True)
    model_version: Mapped[str] = mapped_column(String(100), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


def new_draft_id() -> str:
    return f"d_{uuid.uuid4().hex[:10]}"


class Draft(Base):
    __tablename__ = "drafts"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_draft_id)
    message_id: Mapped[str] = mapped_column(String(32), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    text: Mapped[str] = mapped_column(Text)
    original_text: Mapped[str] = mapped_column(Text)  # as generated: to know if the agent edited it
    sources: Mapped[list] = mapped_column(JSON, default=list)
    commitments: Mapped[list] = mapped_column(JSON, default=list)
    generator: Mapped[str] = mapped_column(String(64), default="")  # model name, "template", "manual"
    # proposed | edited | approved | sent | rejected | superseded | failed
    status: Mapped[str] = mapped_column(String(16), default="proposed")
    reject_reason: Mapped[str] = mapped_column(String(500), default="")
    decided_by: Mapped[str | None] = mapped_column(String(32), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

    @property
    def uses_pdf(self) -> bool:
        return any(source.startswith(PDF_SOURCE_PREFIX) for source in self.sources)


class AuditLog(Base):
    """Every action, human or automatic (F-15). Never updated, only appended."""

    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    actor: Mapped[str] = mapped_column(String(64))  # user id or "system"
    action: Mapped[str] = mapped_column(String(32))
    message_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    details: Mapped[dict] = mapped_column(JSON, default=dict)


class HardRuleRow(Base):
    __tablename__ = "hard_rules"

    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))  # keywords | amount_gt
    value: Mapped[str] = mapped_column(Text)
    forced_level: Mapped[str] = mapped_column(String(10))
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Label(Base):
    """Human corrections = real labels, reused by Evidently and the next training."""

    __tablename__ = "labels"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    message_id: Mapped[str] = mapped_column(String(32), index=True)
    field: Mapped[str] = mapped_column(String(16))  # spam_label | importance | category | draft
    old_value: Mapped[str] = mapped_column(String(64), default="")
    new_value: Mapped[str] = mapped_column(String(64))
    by: Mapped[str] = mapped_column(String(32))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class BlockEntry(Base):
    __tablename__ = "blocklist"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    value: Mapped[str] = mapped_column(String(255), unique=True)  # "xyz-mail.biz" or "@spammer"
    type: Mapped[str] = mapped_column(String(16))  # domain | sender
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class SpamSettings(Base):
    __tablename__ = "spam_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    delete_after_30_days: Mapped[bool] = mapped_column(Boolean, default=True)
    never_reply_noreply: Mapped[bool] = mapped_column(Boolean, default=True)
    block_executables: Mapped[bool] = mapped_column(Boolean, default=True)
    alert_on_burst: Mapped[bool] = mapped_column(Boolean, default=False)
