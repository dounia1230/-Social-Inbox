"""Process-independent business metrics from committed workflow records and Redis."""

from datetime import UTC, datetime, timedelta

from common.celery_app import MESSAGE_QUEUE
from common.service import get_db
from fastapi import APIRouter, Depends, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, generate_latest
from prometheus_client.core import CounterMetricFamily, GaugeMetricFamily
from redis import Redis, RedisError
from sqlalchemy import and_, case, distinct, func, or_, select
from sqlalchemy.orm import Session

from workflow.models import AuditLog, Label, MessageState

router = APIRouter()
HUMAN_CORRECTION = or_(Label.field != "draft", Label.new_value.in_(("rejected", "modified")))


class BusinessMetrics:
    def __init__(self, db: Session, redis_url: str):
        self.db = db
        self.redis_url = redis_url

    def collect(self):
        processed = CounterMetricFamily(
            "social_inbox_messages_processed", "Messages analysed", labels=["status", "risk"]
        )
        status = case((AuditLog.action == "classified_spam", "spam"), else_="to_validate")
        risk = func.coalesce(AuditLog.details["risk"].as_string(), "unknown")
        for outcome, level, count in self.db.execute(
            select(status, risk, func.count())
            .where(AuditLog.action.in_(("analyzed", "classified_spam")))
            .group_by(status, risk)
        ):
            processed.add_metric([outcome, level], count)
        yield processed

        corrections = CounterMetricFamily("social_inbox_human_corrections", "Human corrections", labels=["field"])
        for field, count in self.db.execute(
            select(Label.field, func.count()).where(HUMAN_CORRECTION).group_by(Label.field)
        ):
            corrections.add_metric([field], count)
        yield corrections

        sent = CounterMetricFamily("social_inbox_replies_sent", "Replies sent after human approval", labels=["channel"])
        channel = AuditLog.details["channel"].as_string()
        for name, count in self.db.execute(
            select(channel, func.count()).where(AuditLog.action == "sent").group_by(channel)
        ):
            sent.add_metric([name or "unknown"], count)
        yield sent

        total, corrected = self.db.execute(
            select(func.count(distinct(MessageState.message_id)), func.count(distinct(Label.message_id)))
            .select_from(MessageState)
            .outerjoin(Label, and_(Label.message_id == MessageState.message_id, HUMAN_CORRECTION))
            .where(
                MessageState.received_at >= datetime.now(UTC) - timedelta(days=7), MessageState.analysis_state == "done"
            )
        ).one()
        yield GaugeMetricFamily(
            "social_inbox_human_correction_rate",
            "Share of recent analysed messages corrected",
            value=corrected / total if total else 0,
        )

        try:
            with Redis.from_url(self.redis_url, socket_connect_timeout=1, socket_timeout=1) as redis:
                depth = redis.llen(MESSAGE_QUEUE)
        except RedisError:
            yield GaugeMetricFamily("social_inbox_queue_metrics_up", "Redis queue check succeeded", value=0)
        else:
            yield GaugeMetricFamily("social_inbox_queue_metrics_up", "Redis queue check succeeded", value=1)
            yield GaugeMetricFamily("social_inbox_queue_depth", "Messages waiting in the Celery queue", value=depth)


@router.get("/business-metrics", include_in_schema=False)
def business_metrics(request: Request, db: Session = Depends(get_db)) -> Response:
    registry = CollectorRegistry()
    registry.register(BusinessMetrics(db, request.app.state.settings.redis_url))
    return Response(generate_latest(registry), headers={"Content-Type": CONTENT_TYPE_LATEST})
