"""Celery application shared by the services.

Tasks are sent *by name* (`send_task`), so the channel-service does not need
to import the workflow-service code: it only needs Redis.
"""

from celery import Celery

from common.config import get_settings

PROCESS_MESSAGE_TASK = "workflow.process_message"
MESSAGE_QUEUE = "celery"


def make_celery(redis_url: str | None = None) -> Celery:
    url = redis_url or get_settings().redis_url
    app = Celery("social_inbox", broker=url, backend=url)
    app.conf.update(
        task_default_queue=MESSAGE_QUEUE,
        task_acks_late=True,  # a task is removed from the queue only once done
        task_reject_on_worker_lost=True,  # worker crash -> the task is retried
        task_default_retry_delay=5,
        broker_connection_retry_on_startup=True,
    )
    return app
