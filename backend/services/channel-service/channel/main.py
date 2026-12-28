"""channel-service: stores incoming messages and sends approved replies.

Run: uvicorn channel.main:app --port 8000
The pollers (Telegram, Gmail) run in a separate process: python -m channel.poller
"""

from common.celery_app import PROCESS_MESSAGE_TASK, make_celery
from common.config import Settings, get_settings
from common.events import make_redis_publisher
from common.service import create_service_app
from redis import Redis

from channel.adapters import build_adapters
from channel.gmail_oauth import router as gmail_oauth_router
from channel.models import SCHEMA, Base
from channel.routes import router


def make_dispatcher(settings: Settings):
    celery = make_celery(settings.redis_url)
    return lambda message_id: celery.send_task(PROCESS_MESSAGE_TASK, args=[message_id])


def create_app(settings: Settings | None = None, adapters=None, dispatch=None, publish=None):
    settings = settings or get_settings()
    app = create_service_app("channel-service", settings, Base, SCHEMA, [router, gmail_oauth_router])
    app.state.adapters = adapters if adapters is not None else build_adapters(settings)
    app.state.refresh_configured_gmail = adapters is None
    app.state.gmail_oauth_store = Redis.from_url(settings.redis_url, socket_connect_timeout=1, socket_timeout=2)
    app.state.dispatch = dispatch or make_dispatcher(settings)
    app.state.publish = publish or make_redis_publisher(settings.redis_url)
    return app


app = create_app()
