"""Processing of a received message (cahier des charges, figure 1).

    message stored by channel-service
      -> spam score (M1)            spam? -> archived, no draft, no reply
      -> importance (M2) + category (M3)
      -> final risk = max(M2, hard rules, conversation level)
      -> draft (RAG)                status: to_validate
      -> event message.analyzed     (the frontend refreshes the row)

Runs inside a Celery task; idempotent, so a retried task does no harm.
"""

from collections.abc import Callable
from datetime import datetime

import httpx
from common.enums import SpamVerdict, Status
from common.pdf_context import PdfDocument
from common.risk_rules import HardRule, final_risk
from common.roles import RiskLevel, max_level
from common.text import detect_language
from sqlalchemy import select
from sqlalchemy.orm import Session

from workflow.clients import ServiceClients
from workflow.models import AuditLog, BlockEntry, Draft, HardRuleRow, MessageState, SpamSettings

SPAM_REASONS = {
    "phishing": "Lien suspect ou demande d'identifiants",
    "spam": "Contenu promotionnel non sollicité",
    "suspect": "Score intermédiaire, à vérifier",
    "newsletter": "Envoi de masse (désinscription)",
}


def load_rules(db: Session) -> list[HardRule]:
    return [
        HardRule(r.id, r.kind, r.value, RiskLevel(r.forced_level), r.active)
        for r in db.scalars(select(HardRuleRow)).all()
    ]


def conversation_level(db: Session, conversation_id: str, except_id: str) -> RiskLevel | None:
    levels = db.scalars(
        select(MessageState.risk_level).where(
            MessageState.conversation_id == conversation_id,
            MessageState.message_id != except_id,
            MessageState.analysis_state == "done",
        )
    ).all()
    return max_level(*levels) if levels else None


def is_blocked(db: Session, handle: str) -> bool:
    handle = (handle or "").lower()
    for entry in db.scalars(select(BlockEntry)).all():
        v = entry.value.lower()
        if (entry.type == "domain" and handle.endswith(v)) or handle == v:
            return True
    return False


def audit(db: Session, actor: str, action: str, message_id: str | None, **details) -> None:
    db.add(AuditLog(actor=actor, action=action, message_id=message_id, details=details))


def create_draft(
    db: Session,
    clients: ServiceClients,
    state: MessageState,
    instruction: str = "",
    actor: str = "system",
    *,
    pdfs: list[PdfDocument] | None = None,
) -> Draft:
    """Ask the draft-service for a new version; older versions are superseded."""
    assert state.spam_verdict == SpamVerdict.CLEAN, "spam never gets a draft"
    out = clients.generate_draft(
        state.text,
        state.contact_name,
        state.category,
        instruction,
        state.risk_level,
        pdfs=pdfs,
        subject=state.subject,
    )
    previous = db.scalars(select(Draft).where(Draft.message_id == state.message_id)).all()
    for d in previous:
        if d.status in ("proposed", "edited", "failed"):
            d.status = "superseded"
    draft = Draft(
        message_id=state.message_id,
        version=len(previous) + 1,
        text=out["text"],
        original_text=out["text"],
        sources=out.get("sources", []),
        commitments=out.get("commitments", []),
        generator=out.get("generator", ""),
    )
    db.add(draft)
    audit(
        db,
        actor,
        "draft_generated",
        state.message_id,
        version=draft.version,
        generator=draft.generator,
        instruction=instruction,
    )
    return draft


def create_initial_draft(db: Session, clients: ServiceClients, state: MessageState, actor: str = "system") -> None:
    context = clients.pdf_context(state.message_id) if state.channel == "email" else None
    if context is None or not context.has_attachments:
        create_draft(db, clients, state, actor=actor)
    elif context.documents and not context.pending:
        try:
            create_draft(db, clients, state, actor=actor, pdfs=context.documents)
        except (httpx.HTTPStatusError, httpx.RequestError) as exc:
            audit(db, actor, "pdf_draft_unavailable", state.message_id, error=type(exc).__name__)


def process_message(
    db: Session, clients: ServiceClients, publish: Callable[[str, dict], None], message_id: str
) -> MessageState:
    state = db.get(MessageState, message_id)
    if state is not None and state.analysis_state == "done":
        return state  # already processed (task retried after success)

    if state is None:
        msg = clients.get_message(message_id)
        state = MessageState(
            message_id=message_id,
            channel=msg["channel"],
            conversation_id=msg["conversationId"],
            contact_name=msg["contactName"],
            handle=msg["handle"],
            subject=msg.get("subject", ""),
            text=msg["text"],
            received_at=datetime.fromisoformat(msg["receivedAt"]),
            language=detect_language(msg["text"]),
            status=Status.ANALYZING,
        )
        db.add(state)
        db.commit()  # the row appears in the list as "Analyse en cours"

    # 1. Spam (M1) + blocklist + no-reply senders
    pred = clients.predict(state.text, state.channel, message_id)
    verdict = pred["spam"]["verdict"]
    settings = db.get(SpamSettings, 1) or SpamSettings()
    if is_blocked(db, state.handle):
        verdict, state.spam_reason = SpamVerdict.SPAM, "Expéditeur bloqué"
    elif (
        settings.never_reply_noreply
        and "noreply" in state.handle.replace("-", "").lower()
        and verdict == SpamVerdict.CLEAN
    ):
        verdict = SpamVerdict.NEWSLETTER
    state.spam_verdict = verdict
    state.spam_score = pred["spam"]["score"]
    state.spam_reason = state.spam_reason or SPAM_REASONS.get(verdict, "")
    state.model_version = pred["modelVersion"]

    # 2. Importance (M2 + hard rules + conversation level) and category (M3)
    decision = final_risk(
        state.text,
        pred["importance"]["level"],
        pred["importance"]["confidence"],
        load_rules(db),
        previous_level=conversation_level(db, state.conversation_id, message_id),
    )
    state.risk_level, state.risk_score = decision.level.value, decision.score
    state.risk_reasons, state.risk_alert = decision.reasons, decision.alert
    state.category = pred["category"]["id"]
    state.category_confidence = pred["category"]["confidence"]
    prediction = {
        "spam_label": pred["spam"]["verdict"],
        "importance": pred["importance"]["level"],
        "category": pred["category"]["id"],
    }

    if verdict != SpamVerdict.CLEAN:
        # Rule 2: spam never reaches the draft-service
        state.status = Status.SPAM
        audit(
            db,
            "system",
            "classified_spam",
            message_id,
            verdict=verdict,
            score=state.spam_score,
            risk=state.risk_level,
            prediction=prediction,
        )
    else:
        create_initial_draft(db, clients, state)
        state.status = Status.TO_VALIDATE
        audit(
            db,
            "system",
            "analyzed",
            message_id,
            risk=state.risk_level,
            category=state.category,
            model_version=state.model_version,
            prediction=prediction,
        )

    state.analysis_state = "done"
    db.commit()
    publish("message.analyzed", {"id": message_id, "riskLevel": state.risk_level, "status": state.status})
    return state
