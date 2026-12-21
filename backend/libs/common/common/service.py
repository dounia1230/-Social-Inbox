"""Helpers shared by every internal FastAPI service.

- `require_internal_key`: protects /internal/* routes (only the gateway and the
  Celery worker know the key; the browser never calls a service directly).
- `create_service_app`: builds a FastAPI app with database start-up,
  /health and /metrics, so each service's main.py stays short.
"""

from collections.abc import Callable, Iterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Header, HTTPException, Request
from prometheus_fastapi_instrumentator import Instrumentator
from sqlalchemy.orm import Session

from common.config import Settings
from common.db import create_db_engine, init_db, make_session_factory, session_scope


def require_internal_key(request: Request, x_internal_key: str | None = Header(None)) -> None:
    if x_internal_key != request.app.state.settings.internal_api_key:
        raise HTTPException(status_code=401, detail="not_authenticated")


def get_db(request: Request) -> Iterator[Session]:
    yield from session_scope(request.app.state.session_factory)


def create_service_app(
    name: str,
    settings: Settings,
    base,
    schema: str,
    routers: list[APIRouter],
    on_startup: Callable[[FastAPI], None] | None = None,
    extensions: tuple[str, ...] = (),
) -> FastAPI:
    engine = create_db_engine(settings.database_url, schema)
    session_factory = make_session_factory(engine)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        init_db(engine, base.metadata, schema, extensions)
        if on_startup:
            on_startup(app)
        yield
        engine.dispose()

    app = FastAPI(title=f"Social Inbox – {name}", version="0.2.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = session_factory
    for router in routers:
        app.include_router(router)

    @app.get("/health", tags=["ops"])
    def health() -> dict:
        return {"status": "ok", "service": name}

    Instrumentator().instrument(app).expose(app, include_in_schema=False)
    return app
