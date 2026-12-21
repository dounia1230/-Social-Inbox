"""Business metrics for Prometheus / Grafana.

- messages processed, by final status (spam, to_validate...) and risk level;
- human corrections (labels), by field.
The ratio corrections / processed over 7 days is the "taux de corrections
humaines" alert (> 15 %) of the cahier des charges.
"""

from prometheus_client import Counter
from sqlalchemy import event

from workflow.models import Label, MessageState

PROCESSED = Counter("social_inbox_messages_processed_total", "Messages analysed", ["status", "risk"])
CORRECTIONS = Counter("social_inbox_human_corrections_total", "Human corrections (labels)", ["field"])
SENT = Counter("social_inbox_replies_sent_total", "Replies sent after human approval", ["channel"])


@event.listens_for(Label, "after_insert")
def _count_label(mapper, connection, target: Label) -> None:
    if target.field != "draft" or target.new_value in ("rejected", "modified"):
        CORRECTIONS.labels(target.field).inc()


@event.listens_for(MessageState.status, "set")
def _count_status(target: MessageState, value, oldvalue, initiator) -> None:
    if value == "sent" and oldvalue != "sent":
        SENT.labels(target.channel).inc()
    if value in ("spam", "to_validate") and oldvalue == "analyzing":
        PROCESSED.labels(value, target.risk_level).inc()
