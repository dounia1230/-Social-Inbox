"""Celery worker: runs the message pipeline outside the HTTP requests.

    celery -A workflow.tasks worker --loglevel=info

If a service is down (ml-inference, draft), the task is retried with a growing
delay; the message stays in "analyzing" and is never lost (Redis keeps the
queue, PostgreSQL keeps the message).
"""

from common.celery_app import PROCESS_MESSAGE_TASK, make_celery
from common.config import get_settings
from common.db import create_db_engine, init_db, make_session_factory
from common.events import make_redis_publisher

from workflow.clients import ServiceClients
from workflow.main import seed
from workflow.models import SCHEMA, Base
from workflow.pipeline import process_message

settings = get_settings()
celery = make_celery(settings.redis_url)
_engine = create_db_engine(settings.database_url, SCHEMA)
_sessions = make_session_factory(_engine)
_clients = None
_publish = None


def _deps():
    global _clients, _publish
    if _clients is None:
        init_db(_engine, Base.metadata, SCHEMA)
        seed(_sessions)
        _clients = ServiceClients.from_settings(settings)
        _publish = make_redis_publisher(settings.redis_url)
    return _clients, _publish


@celery.task(
    name=PROCESS_MESSAGE_TASK, autoretry_for=(Exception,), retry_backoff=True, retry_backoff_max=120, max_retries=8
)
def process(message_id: str) -> str:
    clients, publish = _deps()
    with _sessions() as db:
        state = process_message(db, clients, publish, message_id)
        return state.status
