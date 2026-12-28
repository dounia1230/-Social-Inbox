"""Internal routes of the workflow-service, called by the api-gateway.

The gateway authenticates the user (JWT) and passes who they are in the
X-User-Id / X-User-Role headers. The *rights* are still checked here, next to
the data: an agent can never approve a critical draft, whatever the frontend
shows (rule 1, server-side).
"""

import re
from datetime import UTC, datetime, timedelta

import httpx
from common.enums import CATEGORIES, SpamVerdict, Status
from common.roles import RiskLevel, Role, can_validate
from common.schemas import CamelModel
from common.service import get_db, require_internal_key
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from workflow.models import AuditLog, BlockEntry, Draft, HardRuleRow, Label, MessageState, SpamSettings
from workflow.pipeline import audit, create_draft, create_initial_draft

router = APIRouter(prefix="/internal", dependencies=[Depends(require_internal_key)])

PRIORITY = {"critical": 0, "high": 1, "medium": 2, "low": 3}
VERDICT_LABEL = {"suspect": "Suspect", "spam": "Publicité", "phishing": "Phishing", "newsletter": "Newsletter"}
TAB_VERDICT = {"suspect": "suspect", "spam": "spam", "quarantine": "phishing", "newsletter": "newsletter"}


class User:
    def __init__(self, id: str, role: str, name: str):
        self.id, self.role, self.name = id, role, name


def current_user(
    x_user_id: str = Header("system"), x_user_role: str = Header("agent"), x_user_name: str = Header("")
) -> User:
    return User(x_user_id, x_user_role, x_user_name)


def admin_only(user: User = Depends(current_user)) -> User:
    if user.role != Role.ADMIN:
        raise HTTPException(403, "forbidden")
    return user


def get_state(db: Session, message_id: str, *, for_update: bool = False) -> MessageState:
    state = db.get(MessageState, message_id, with_for_update=for_update)
    if state is None:
        raise HTTPException(404, "not_found")
    return state


def latest_draft(db: Session, message_id: str) -> Draft | None:
    return db.scalar(select(Draft).where(Draft.message_id == message_id).order_by(Draft.version.desc()))


def draft_is_restricted(draft: Draft | None, user: User) -> bool:
    return draft is not None and draft.uses_pdf and user.role != Role.ADMIN


def require_draft_access(draft: Draft | None, user: User) -> None:
    if draft_is_restricted(draft, user):
        raise HTTPException(403, "forbidden_pdf_draft")


def iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:  # SQLite drops the timezone; values are stored in UTC
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


def since(days: int) -> datetime:
    return datetime.now(UTC) - timedelta(days=days)


# ============================================================================ inbox
def list_item(s: MessageState) -> dict:
    return {
        "id": s.message_id,
        "contact": {"name": s.contact_name},
        "channel": s.channel,
        "preview": s.text[:120] + ("…" if len(s.text) > 120 else ""),
        "receivedAt": iso(s.received_at),
        "category": {"id": s.category, "label": CATEGORIES.get(s.category, s.category)},
        "risk": {"level": s.risk_level, "score": s.risk_score},
        "status": s.status,
        "attachmentsCount": 0,
        "confidence": round(s.category_confidence, 2),
    }


@router.get("/messages")
def list_messages(
    filter: str = "", category: str = "", q: str = "", page: int = 1, pageSize: int = 20, db: Session = Depends(get_db)
) -> dict:
    stmt = select(MessageState).where(MessageState.status != Status.SPAM)
    if filter == "to_validate":
        stmt = stmt.where(MessageState.status == Status.TO_VALIDATE)
    elif filter == "high_risk":
        stmt = stmt.where(MessageState.risk_level.in_(["high", "critical"]))
    elif filter == "critical":
        stmt = stmt.where(MessageState.risk_level == "critical")
    if category:
        stmt = stmt.where(MessageState.category == category)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(MessageState.text.ilike(like) | MessageState.contact_name.ilike(like))
    rows = db.scalars(stmt).all()
    # F-09: messages still waiting first, then by risk, then the oldest first.
    waiting = {Status.ANALYZING, Status.TO_VALIDATE, Status.FAILED}
    rows.sort(key=lambda s: (s.status not in waiting, PRIORITY[s.risk_level], s.received_at))
    start = (max(page, 1) - 1) * pageSize
    return {"items": [list_item(s) for s in rows[start : start + pageSize]], "total": len(rows)}


@router.get("/messages/{message_id}")
def message_detail(message_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    s = get_state(db, message_id)
    d = latest_draft(db, message_id)
    pdf_restricted = draft_is_restricted(d, user)
    order = re.search(r"#\d{3,}", s.text)
    window = {"open": True, "hoursLeft": None}
    if s.channel == "whatsapp":  # WhatsApp only allows free replies within 24 h
        left = (
            24 - (datetime.now(UTC) - s.received_at.replace(tzinfo=s.received_at.tzinfo or UTC)).total_seconds() / 3600
        )
        window = {"open": left > 0, "hoursLeft": max(0, round(left))}
    return {
        "id": s.message_id,
        "channel": s.channel,
        "contact": {"name": s.contact_name, "handle": s.handle, "orderRef": order.group(0) if order else None},
        "subject": s.subject,
        "text": s.text,
        "receivedAt": iso(s.received_at),
        "language": s.language,
        "status": s.status,
        "assignedTo": s.assigned_to,
        "attachments": [],
        "analysis": {
            "state": s.analysis_state,
            "spam": {"verdict": s.spam_verdict, "score": s.spam_score},
            "category": {
                "id": s.category,
                "label": CATEGORIES.get(s.category, s.category),
                "confidence": round(s.category_confidence, 2),
            },
            "risk": {"level": s.risk_level, "score": s.risk_score, "reasons": s.risk_reasons, "alert": s.risk_alert},
            "modelVersion": s.model_version,
        },
        "draft": None
        if d is None or d.status == "superseded" or pdf_restricted
        else {
            "id": d.id,
            "version": d.version,
            "text": d.text,
            "sources": d.sources,
            "commitments": d.commitments,
            "status": d.status,
        },
        "channelWindow": window,
        "permissions": {
            "canApprove": not pdf_restricted and can_validate(user.role, s.risk_level),
            **({"pdfDraftRestricted": True} if pdf_restricted else {}),
        },
    }


class DraftEdit(CamelModel):
    text: str


class Instruction(CamelModel):
    instruction: str = ""
    use_pdfs: bool = False


class Reason(CamelModel):
    reason: str = ""


class ManualReply(CamelModel):
    text: str


class Assign(CamelModel):
    user_id: str


def editable(db: Session, draft_id: str, user: User) -> tuple[Draft, MessageState]:
    message_id = db.scalar(select(Draft.message_id).where(Draft.id == draft_id))
    if message_id is None:
        raise HTTPException(404, "not_found")
    s = get_state(db, message_id, for_update=True)
    d = db.get(Draft, draft_id)
    require_draft_access(d, user)
    if d.status not in ("proposed", "edited", "failed") or s.status not in (Status.TO_VALIDATE, Status.FAILED):
        raise HTTPException(409, "invalid_state")
    return d, s


@router.put("/drafts/{draft_id}")
def edit_draft(draft_id: str, body: DraftEdit, user: User = Depends(current_user), db: Session = Depends(get_db)):
    d, _ = editable(db, draft_id, user)
    d.text, d.status = body.text, "edited"
    audit(db, user.id, "draft_edited", d.message_id, draft=d.id)
    db.commit()
    return {"id": d.id, "version": d.version, "text": d.text, "sources": d.sources, "commitments": d.commitments}


@router.post("/messages/{message_id}/draft/regenerate")
def regenerate(
    message_id: str,
    body: Instruction,
    request: Request,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    s = get_state(db, message_id, for_update=True)
    if s.spam_verdict != SpamVerdict.CLEAN or s.status not in (Status.TO_VALIDATE, Status.FAILED):
        raise HTTPException(409, "invalid_state")
    latest = latest_draft(db, message_id)
    require_draft_access(latest, user)
    clients = request.app.state.clients
    require_pdfs = body.use_pdfs or (latest is not None and latest.uses_pdf)
    if require_pdfs and user.role != Role.ADMIN:
        raise HTTPException(403, "forbidden_pdf_draft")
    try:
        context = clients.pdf_context(message_id) if require_pdfs or s.channel == "email" else None
        pdf_only = context is not None and (require_pdfs or context.has_attachments)
        if pdf_only:
            if user.role != Role.ADMIN:
                raise HTTPException(403, "forbidden_pdf_draft")
            if context.pending:
                raise HTTPException(409, "pdf_scan_pending")
            if not context.documents:
                raise HTTPException(422, "pdf_text_unavailable")
            d = create_draft(db, clients, s, body.instruction, actor=user.id, pdfs=context.documents)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 422:
            raise HTTPException(422, "pdf_answer_not_grounded") from None
        raise HTTPException(503, "pdf_drafting_unavailable") from None
    except httpx.RequestError:
        raise HTTPException(503, "pdf_drafting_unavailable") from None
    if not pdf_only:
        d = create_draft(db, clients, s, body.instruction, actor=user.id)
    db.commit()
    return {"id": d.id, "version": d.version, "text": d.text, "sources": d.sources, "commitments": d.commitments}


def approve_and_send(db: Session, request: Request, d: Draft, s: MessageState, user: User) -> dict:
    """Rule 1: the human approval is recorded *before* anything is sent."""
    if s.spam_verdict != SpamVerdict.CLEAN:
        raise HTTPException(409, "invalid_state")  # rule 2, belt and braces
    if not can_validate(user.role, s.risk_level):
        audit(db, user.id, "approve_refused", s.message_id, risk=s.risk_level, role=user.role)
        db.commit()
        raise HTTPException(403, "forbidden_risk_level")

    d.status, d.decided_by, d.decided_at = "approved", user.id, datetime.now(UTC)
    s.status = Status.APPROVED
    audit(db, user.id, "approved", s.message_id, draft=d.id, risk=s.risk_level, edited=d.text != d.original_text)
    db.commit()

    result = request.app.state.clients.send(d.id, s.message_id, d.text)
    if result["status"] == "sent":
        d.status, s.status = "sent", Status.SENT
        s.sent_at = datetime.fromisoformat(result["sentAt"].replace("Z", "+00:00"))
        outcome = "accepted" if d.text == d.original_text else "modified"
        if d.generator != "manual":
            db.add(Label(message_id=s.message_id, field="draft", new_value=outcome, by=user.id))
        audit(db, "system", "sent", s.message_id, draft=d.id, channel=s.channel)
        db.commit()
        request.app.state.publish("message.sent", {"id": s.message_id})
    else:
        d.status, s.status = "failed", Status.FAILED
        audit(db, "system", "send_failed", s.message_id, draft=d.id, error=result.get("error", ""))
        db.commit()
    return {"status": s.status, "sentAt": iso(s.sent_at)}


@router.post("/drafts/{draft_id}/approve")
def approve(draft_id: str, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    d, s = editable(db, draft_id, user)
    latest = latest_draft(db, s.message_id)
    if latest.id != d.id:  # an older version can't be approved
        raise HTTPException(409, "invalid_state")
    return approve_and_send(db, request, d, s, user)


@router.post("/drafts/{draft_id}/reject")
def reject(draft_id: str, body: Reason, user: User = Depends(current_user), db: Session = Depends(get_db)):
    d, s = editable(db, draft_id, user)
    d.status, d.reject_reason = "rejected", body.reason
    d.decided_by, d.decided_at = user.id, datetime.now(UTC)
    s.status = Status.REJECTED
    db.add(Label(message_id=s.message_id, field="draft", new_value="rejected", by=user.id))
    audit(db, user.id, "rejected", s.message_id, draft=d.id, reason=body.reason)
    db.commit()
    return {"status": s.status}


@router.post("/messages/{message_id}/reply")
def manual_reply(
    message_id: str,
    body: ManualReply,
    request: Request,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """An agent writes the reply: same rights check, same send path."""
    s = get_state(db, message_id, for_update=True)
    if s.status not in (Status.TO_VALIDATE, Status.FAILED, Status.REJECTED):
        raise HTTPException(409, "invalid_state")
    require_draft_access(latest_draft(db, message_id), user)
    for old in db.scalars(select(Draft).where(Draft.message_id == message_id)).all():
        if old.status in ("proposed", "edited", "failed"):
            old.status = "superseded"
    version = db.scalar(select(func.count()).select_from(Draft).where(Draft.message_id == message_id)) + 1
    d = Draft(message_id=message_id, version=version, text=body.text, original_text=body.text, generator="manual")
    db.add(d)
    db.flush()
    return approve_and_send(db, request, d, s, user)


@router.post("/messages/{message_id}/assign")
def assign(message_id: str, body: Assign, user: User = Depends(current_user), db: Session = Depends(get_db)):
    s = get_state(db, message_id)
    s.assigned_to = body.user_id
    audit(db, user.id, "assigned", message_id, to=body.user_id)
    db.commit()
    return {"id": message_id, "assignedTo": s.assigned_to}


@router.post("/messages/{message_id}/escalate")
def escalate(message_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Hand over to the admin: the level goes to critical (it can only go up)."""
    s = get_state(db, message_id)
    if s.risk_level != RiskLevel.CRITICAL:
        db.add(
            Label(
                message_id=message_id,
                field="importance",
                old_value=s.risk_level,
                new_value=RiskLevel.CRITICAL,
                by=user.id,
            )
        )
        s.risk_level = RiskLevel.CRITICAL
        s.risk_reasons = [*s.risk_reasons, "Escaladé par un agent"]
        s.risk_alert = "Risque critique : seul un administrateur peut valider."
    s.escalated = True
    audit(db, user.id, "escalated", message_id)
    db.commit()
    return {"id": message_id, "risk": {"level": s.risk_level, "score": s.risk_score}}


@router.get("/counters")
def counters(db: Session = Depends(get_db)) -> dict:
    def count(*where):
        return db.scalar(select(func.count()).select_from(MessageState).where(*where))

    return {
        "inbox": count(MessageState.status != Status.SPAM),
        "toValidate": count(MessageState.status == Status.TO_VALIDATE),
        "spam": count(MessageState.status == Status.SPAM),
    }


@router.get("/categories")
def categories(db: Session = Depends(get_db)) -> list[dict]:
    counts = dict(
        db.execute(
            select(MessageState.category, func.count())
            .where(MessageState.status != Status.SPAM)
            .group_by(MessageState.category)
        ).all()
    )
    return [{"id": cid, "label": label, "count": counts.get(cid, 0)} for cid, label in CATEGORIES.items()]


@router.get("/messages/{message_id}/conversation")
def conversation(message_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> list[dict]:
    """Every message of the same conversation, with the replies that were sent."""
    s = get_state(db, message_id)
    rows = db.scalars(
        select(MessageState).where(MessageState.conversation_id == s.conversation_id).order_by(MessageState.received_at)
    ).all()
    out = []
    for r in rows:
        out.append(
            {
                "id": r.message_id,
                "direction": "in",
                "text": r.text,
                "at": iso(r.received_at),
                "status": r.status,
                "riskLevel": r.risk_level,
                "current": r.message_id == message_id,
            }
        )
        sent = db.scalar(select(Draft).where(Draft.message_id == r.message_id, Draft.status == "sent"))
        if sent:
            out.append(
                {
                    "id": sent.id,
                    "direction": "out",
                    "text": "Réponse basée sur un PDF, réservée aux administrateurs."
                    if draft_is_restricted(sent, user)
                    else sent.text,
                    "at": iso(r.sent_at or sent.decided_at),
                    "status": "sent",
                }
            )
    return out


class CategoryChange(CamelModel):
    category: str


@router.get("/reclassify")
def to_reclassify(maxConfidence: float = 0.8, db: Session = Depends(get_db)) -> dict:
    """Messages whose category the model is unsure of (M3 confidence below the threshold)."""
    rows = db.scalars(
        select(MessageState)
        .where(
            MessageState.status != Status.SPAM,
            MessageState.analysis_state == "done",
            MessageState.category_confidence < maxConfidence,
        )
        .order_by(MessageState.category_confidence)
    ).all()
    return {"items": [list_item(r) for r in rows], "total": len(rows)}


@router.post("/messages/{message_id}/category")
def change_category(
    message_id: str, body: CategoryChange, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict:
    """Human correction of M3: stored as a label for Evidently and the next training."""
    if body.category not in CATEGORIES:
        raise HTTPException(422, "unknown category")
    s = get_state(db, message_id)
    if body.category != s.category:
        db.add(
            Label(message_id=message_id, field="category", old_value=s.category, new_value=body.category, by=user.id)
        )
        audit(db, user.id, "category_changed", message_id, old=s.category, new=body.category)
        s.category = body.category
    s.category_confidence = 1.0  # confirmed by a human
    db.commit()
    return list_item(s)


@router.get("/audit")
def audit_log(messageId: str = "", limit: int = 50, db: Session = Depends(get_db)) -> list[dict]:
    from workflow.models import AuditLog

    stmt = select(AuditLog).order_by(AuditLog.id.desc()).limit(limit)
    if messageId:
        stmt = stmt.where(AuditLog.message_id == messageId)
    return [
        {"at": iso(a.at), "actor": a.actor, "action": a.action, "messageId": a.message_id, "details": a.details}
        for a in db.scalars(stmt)
    ]


# ============================================================================ risk
class RuleIn(CamelModel):
    kind: str = "keywords"
    value: str
    forced_level: RiskLevel


class RulePatch(CamelModel):
    active: bool


def rule_out(r: HardRuleRow) -> dict:
    from common.risk_rules import HardRule

    rule = HardRule(r.id, r.kind, r.value, RiskLevel(r.forced_level), r.active)
    return {"id": r.id, "condition": rule.condition, "forcedLevel": r.forced_level, "active": r.active}


@router.get("/risk/rules")
def get_rules(db: Session = Depends(get_db)) -> list[dict]:
    return [rule_out(r) for r in db.scalars(select(HardRuleRow).order_by(HardRuleRow.id))]


@router.post("/risk/rules")
def add_rule(body: RuleIn, user: User = Depends(admin_only), db: Session = Depends(get_db)) -> dict:
    if body.kind not in ("keywords", "amount_gt"):
        raise HTTPException(422, "kind must be keywords or amount_gt")
    n = db.scalar(select(func.count()).select_from(HardRuleRow)) + 1
    rule = HardRuleRow(id=f"r{n}", kind=body.kind, value=body.value, forced_level=body.forced_level)
    while db.get(HardRuleRow, rule.id):
        n += 1
        rule.id = f"r{n}"
    db.add(rule)
    audit(db, user.id, "rule_added", None, rule=rule.id)
    db.commit()
    return rule_out(rule)


@router.patch("/risk/rules/{rule_id}")
def patch_rule(rule_id: str, body: RulePatch, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    rule = db.get(HardRuleRow, rule_id)
    if rule is None:
        raise HTTPException(404, "not_found")
    rule.active = body.active
    audit(db, user.id, "rule_toggled", None, rule=rule_id, active=body.active)
    db.commit()
    return rule_out(rule)


@router.get("/risk/stats")
def risk_stats(days: int = 7, db: Session = Depends(get_db)) -> dict:
    rows = db.scalars(
        select(MessageState).where(MessageState.received_at >= since(days), MessageState.status != Status.SPAM)
    ).all()
    total = len(rows) or 1
    dist = {lv: round(100 * sum(r.risk_level == lv for r in rows) / total) for lv in PRIORITY}
    ids = {r.message_id for r in rows}
    labels = db.scalars(select(Label).where(Label.at >= since(days))).all()
    raised = {lb.message_id for lb in labels if lb.field == "importance" and lb.message_id in ids}
    corrected = {lb.message_id for lb in labels if lb.field != "draft" and lb.message_id in ids}
    low_checked = sum(1 for r in rows if r.risk_level == "low" and r.status in (Status.SENT, Status.REJECTED))
    return {
        "distribution": {
            "low": dist["low"],
            "medium": dist["medium"],
            "high": dist["high"],
            "critical": dist["critical"],
        },
        "quality": {
            "missedRiskRate": round(100 * len(raised) / total, 1),
            "humanCorrectedRate": round(100 * len(corrected) / total),
            "lowCheckedPerWeek": round(low_checked * 7 / max(days, 1)),
        },
    }


# ============================================================================ spam
@router.get("/spam/summary")
def spam_summary(db: Session = Depends(get_db)) -> dict:
    today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    spam = db.scalars(select(MessageState).where(MessageState.status == Status.SPAM)).all()
    all_30 = db.scalars(select(MessageState).where(MessageState.received_at >= since(30))).all()
    not_spam_30 = db.scalar(
        select(func.count())
        .select_from(Label)
        .where(Label.field == "spam_label", Label.new_value == "ham", Label.at >= since(30))
    )
    filtered_30 = sum(r.spam_verdict != "clean" or r.status == Status.SPAM for r in all_30) + not_spam_30
    tab = {t: sum(r.spam_verdict == v for r in spam) for t, v in TAB_VERDICT.items()}

    def aware(dt):
        return dt if dt.tzinfo else dt.replace(tzinfo=UTC)

    return {
        "blockedToday": sum(aware(r.received_at) >= today and r.spam_verdict in ("spam", "phishing") for r in spam),
        "filteredBeforeAiRate": round(100 * filtered_30 / len(all_30)) if all_30 else 0,
        "suspectsToReview": tab["suspect"],
        "falsePositiveRate30d": round(100 * not_spam_30 / filtered_30, 1) if filtered_30 else 0,
        "quarantined": tab["quarantine"],
        "tabCounts": tab,
    }


@router.get("/spam/messages")
def spam_messages(tab: str = "suspect", page: int = 1, pageSize: int = 20, db: Session = Depends(get_db)) -> dict:
    verdict = TAB_VERDICT.get(tab, "suspect")
    rows = db.scalars(
        select(MessageState)
        .where(MessageState.status == Status.SPAM, MessageState.spam_verdict == verdict)
        .order_by(MessageState.received_at.desc())
    ).all()
    start = (max(page, 1) - 1) * pageSize
    return {
        "items": [
            {
                "id": r.message_id,
                "sender": r.handle or r.contact_name,
                "senderLabel": VERDICT_LABEL[verdict],
                "channel": r.channel,
                "verdict": r.spam_verdict,
                "score": r.spam_score,
                "reason": r.spam_reason,
                "preview": r.text[:120],
            }
            for r in rows[start : start + pageSize]
        ],
        "total": len(rows),
    }


@router.post("/spam/messages/{message_id}/not-spam")
def not_spam(message_id: str, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Back to the inbox + a human label that feeds Evidently and the next training."""
    s = get_state(db, message_id)
    if s.status != Status.SPAM:
        raise HTTPException(409, "invalid_state")
    db.add(Label(message_id=message_id, field="spam_label", old_value=s.spam_verdict, new_value="ham", by=user.id))
    audit(db, user.id, "not_spam", message_id, previous=s.spam_verdict)
    s.spam_verdict, s.spam_reason = SpamVerdict.CLEAN, ""
    create_initial_draft(db, request.app.state.clients, s, actor=user.id)
    s.status = Status.TO_VALIDATE
    db.commit()
    request.app.state.publish("message.analyzed", {"id": message_id, "riskLevel": s.risk_level, "status": s.status})
    return {"id": message_id, "status": s.status}


@router.post("/spam/messages/{message_id}/block")
def block_sender(message_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    s = get_state(db, message_id)
    value = s.handle.split("@")[-1] if "@" in s.handle and "." in s.handle else (s.handle or s.contact_name)
    kind = "domain" if "." in value and not value.startswith("@") else "sender"
    if not db.scalar(select(BlockEntry).where(BlockEntry.value == value)):
        db.add(BlockEntry(value=value, type=kind))
    if s.status != Status.SPAM:
        s.status, s.spam_verdict = Status.SPAM, SpamVerdict.SPAM
    s.spam_reason = "Expéditeur bloqué"
    audit(db, user.id, "blocked", message_id, value=value)
    db.commit()
    return {"value": value, "type": kind}


class BlockIn(CamelModel):
    value: str
    type: str = "domain"


@router.get("/blocklist")
def get_blocklist(db: Session = Depends(get_db)) -> list[dict]:
    return [{"id": b.id, "value": b.value, "type": b.type} for b in db.scalars(select(BlockEntry))]


@router.post("/blocklist")
def add_block(body: BlockIn, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    entry = db.scalar(select(BlockEntry).where(BlockEntry.value == body.value))
    if entry is None:
        entry = BlockEntry(value=body.value.strip().lower(), type=body.type)
        db.add(entry)
        audit(db, user.id, "blocklist_add", None, value=entry.value)
        db.commit()
    return {"id": entry.id, "value": entry.value, "type": entry.type}


@router.delete("/blocklist/{entry_id}")
def delete_block(entry_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    entry = db.get(BlockEntry, entry_id)
    if entry is None:
        raise HTTPException(404, "not_found")
    db.delete(entry)
    audit(db, user.id, "blocklist_remove", None, value=entry.value)
    db.commit()
    return {"ok": True}


@router.get("/allowlist/count")
def allowlist_count(db: Session = Depends(get_db)) -> dict:
    """Protected contacts: anyone we already replied to."""
    n = db.scalar(select(func.count(func.distinct(MessageState.handle))).where(MessageState.status == Status.SENT))
    return {"count": n}


class SpamSettingsIn(CamelModel):
    delete_after_30_days: bool
    never_reply_noreply: bool
    block_executables: bool
    alert_on_burst: bool


def settings_out(s: SpamSettings) -> dict:
    return {
        "deleteAfter30Days": s.delete_after_30_days,
        "neverReplyNoreply": s.never_reply_noreply,
        "blockExecutables": s.block_executables,
        "alertOnBurst": s.alert_on_burst,
    }


@router.get("/spam/settings")
def get_spam_settings(db: Session = Depends(get_db)) -> dict:
    return settings_out(db.get(SpamSettings, 1))


@router.put("/spam/settings")
def put_spam_settings(body: SpamSettingsIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    s = db.get(SpamSettings, 1)
    s.delete_after_30_days, s.never_reply_noreply = body.delete_after_30_days, body.never_reply_noreply
    s.block_executables, s.alert_on_burst = body.block_executables, body.alert_on_burst
    audit(db, user.id, "spam_settings", None, **settings_out(s))
    db.commit()
    return settings_out(s)


# ============================================================================ data for dashboard + MLOps
@router.get("/stats-data")
def stats_data(days: int = 7, db: Session = Depends(get_db)) -> dict:
    """Raw rows; the dashboard-service does the aggregation."""
    start = since(days * 2)  # current + previous period, for "previous" values
    states = db.scalars(select(MessageState).where(MessageState.received_at >= start)).all()
    drafts = db.scalars(select(Draft).where(Draft.created_at >= start)).all()
    labels = db.scalars(select(Label).where(Label.at >= start)).all()
    return {
        "messages": [
            {
                "id": s.message_id,
                "channel": s.channel,
                "receivedAt": iso(s.received_at),
                "sentAt": iso(s.sent_at),
                "riskLevel": s.risk_level,
                "status": s.status,
                "spamVerdict": s.spam_verdict,
                "category": s.category,
            }
            for s in states
        ],
        "drafts": [
            {
                "messageId": d.message_id,
                "status": d.status,
                "generator": d.generator,
                "edited": d.text != d.original_text,
            }
            for d in drafts
        ],
        "labels": [
            {"messageId": lb.message_id, "field": lb.field, "old": lb.old_value, "new": lb.new_value} for lb in labels
        ],
    }


@router.get("/export")
def export(days: int = 7, db: Session = Depends(get_db)) -> list[dict]:
    """This week's messages with predictions and human corrections (monitoring/drift.py)."""
    recent = select(MessageState).where(MessageState.received_at >= since(days), MessageState.analysis_state == "done")
    recent_ids = recent.with_only_columns(MessageState.message_id)
    audit_rows = db.scalars(
        select(AuditLog)
        .where(AuditLog.message_id.in_(recent_ids), AuditLog.action.in_(("analyzed", "classified_spam")))
        .order_by(AuditLog.id)
    )
    predictions = {row.message_id: row.details["prediction"] for row in audit_rows if "prediction" in row.details}
    originals: dict[str, dict] = {}
    labels: dict[str, dict] = {}
    for lb in db.scalars(select(Label).where(Label.message_id.in_(recent_ids)).order_by(Label.id)):
        originals.setdefault(lb.message_id, {}).setdefault(lb.field, lb.old_value)
        labels.setdefault(lb.message_id, {})[lb.field] = lb.new_value
    rows = []
    for s in db.scalars(recent):
        prediction = predictions.get(s.message_id)
        original = prediction or originals.get(s.message_id, {})
        rows.append(
            {
                "message_id": s.message_id,
                "date": iso(s.received_at),
                "channel": s.channel,
                "text": s.text,
                "predicted_spam": original.get("spam_label") or s.spam_verdict,
                "predicted_importance": original.get("importance") or s.risk_level,
                "predicted_category": original.get("category") or s.category,
                "prediction_source": "model" if prediction else "workflow",
                "model_version": s.model_version,
                "corrections": labels.get(s.message_id, {}),
            }
        )
    return rows
