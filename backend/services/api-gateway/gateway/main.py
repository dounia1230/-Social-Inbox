"""api-gateway application.

`create_app()` is a factory so the tests can build the app with their own
settings (in-memory SQLite) without touching PostgreSQL.

Run locally:  uvicorn gateway.main:app --reload --port 8000
"""

from contextlib import asynccontextmanager

from common.config import Settings, get_settings
from common.db import create_db_engine, init_db, make_session_factory
from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from prometheus_fastapi_instrumentator import Instrumentator

from gateway.models import SCHEMA, Base
from gateway.routes_auth import router as auth_router
from gateway.seed import seed_users

API_PREFIX = "/api/v1"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    engine = create_db_engine(settings.database_url, SCHEMA)
    session_factory = make_session_factory(engine)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # At start-up: create schema + tables, then the demo accounts.
        init_db(engine, Base.metadata, SCHEMA)
        with session_factory() as db:
            seed_users(db, settings)
        yield
        engine.dispose()

    app = FastAPI(title="Social Inbox – api-gateway", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.session_factory = session_factory

    # The Next.js frontend runs on another origin (localhost:3000).
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    api = APIRouter(prefix=API_PREFIX)
    api.include_router(auth_router)
    app.include_router(api)

    @app.get("/health", tags=["ops"])
    def health() -> dict:
        return {"status": "ok", "service": "api-gateway"}

    # Exposes /metrics for Prometheus (requests, latency, status codes).
    Instrumentator().instrument(app).expose(app, include_in_schema=False)
    return app


app = create_app()
