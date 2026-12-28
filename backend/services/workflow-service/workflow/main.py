"""workflow-service: message states, validation rules, audit log, hard risk rules.

Run the API:     uvicorn workflow.main:app --port 8000
Run the worker:  celery -A workflow.tasks worker --loglevel=info
"""

from common.config import Settings, get_settings
from common.events import make_redis_publisher
from common.risk_rules import DEFAULT_RULES
from common.service import create_service_app

from workflow.clients import ServiceClients
from workflow.metrics import router as metrics_router
from workflow.models import SCHEMA, Base, HardRuleRow, SpamSettings
from workflow.routes import router


def seed(session_factory) -> None:
    """Default hard rules and spam settings, created once."""
    with session_factory() as db:
        for rule in DEFAULT_RULES:
            if db.get(HardRuleRow, rule.id) is None:
                db.add(
                    HardRuleRow(
                        id=rule.id,
                        kind=rule.kind,
                        value=rule.value,
                        forced_level=rule.forced_level.value,
                        active=rule.active,
                    )
                )
        if db.get(SpamSettings, 1) is None:
            db.add(SpamSettings(id=1))
        db.commit()


def create_app(settings: Settings | None = None, clients: ServiceClients | None = None, publish=None):
    settings = settings or get_settings()
    app = create_service_app(
        "workflow-service",
        settings,
        Base,
        SCHEMA,
        [router, metrics_router],
        on_startup=lambda a: seed(a.state.session_factory),
    )
    app.state.clients = clients or ServiceClients.from_settings(settings)
    app.state.publish = publish or make_redis_publisher(settings.redis_url)
    return app


app = create_app()
