"""api-gateway application.

`create_app()` is a factory so the tests can build the app with their own
settings (in-memory SQLite) without touching PostgreSQL.

Run locally:  uvicorn gateway.main:app --reload --port 8000
"""

import time
from contextlib import asynccontextmanager

import httpx
from common.config import Settings, get_settings
from common.db import create_db_engine, init_db, make_session_factory
from fastapi import APIRouter, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from prometheus_fastapi_instrumentator import Instrumentator

from gateway.auth import KeycloakVerifier
from gateway.models import SCHEMA, Base
from gateway.routes_api import events_router
from gateway.routes_api import router as api_router
from gateway.routes_auth import router as auth_router
from gateway.seed import seed_users

API_PREFIX = "/api/v1"


def create_app(settings: Settings | None = None, services: dict | None = None, keycloak=None) -> FastAPI:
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
    # OAuth2 resource server: verifies Keycloak tokens when enabled (gateway/auth.py)
    app.state.keycloak = keycloak or (KeycloakVerifier(settings) if settings.keycloak_enabled else None)
    app.state.session_factory = session_factory

    # The Next.js frontend runs on another origin (localhost:3000).
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Clients towards the internal services (replaced by in-process apps in the tests)
    internal = {"X-Internal-Key": settings.internal_api_key}
    app.state.services = services or {
        "workflow": httpx.Client(base_url=settings.workflow_url, headers=internal, timeout=130),
        "channel": httpx.Client(base_url=settings.channel_url, headers=internal, timeout=30),
        "dashboard": httpx.Client(base_url=settings.dashboard_url, headers=internal, timeout=30),
        "ml": httpx.Client(base_url=settings.ml_url, headers={"X-API-Key": settings.ml_api_key}, timeout=10),
    }

    @app.middleware("http")
    async def login_rate_limit(request: Request, call_next):
        """Rate limiting: at most 10 login attempts per minute per IP (brute force)."""
        if request.url.path == f"{API_PREFIX}/auth/login" and request.method == "POST":
            ip = request.client.host if request.client else "?"
            now = time.monotonic()
            hits = [t for t in attempts.get(ip, []) if now - t < 60]
            if len(hits) >= 10:
                return JSONResponse({"detail": "too_many_requests"}, status_code=429)
            attempts[ip] = [*hits, now]
        return await call_next(request)

    attempts: dict[str, list[float]] = {}

    api = APIRouter(prefix=API_PREFIX)
    api.include_router(auth_router)
    api.include_router(api_router)
    api.include_router(events_router)
    app.include_router(api)

    @app.get("/health", tags=["ops"])
    def health() -> dict:
        return {"status": "ok", "service": "api-gateway"}

    # Exposes /metrics for Prometheus (requests, latency, status codes).
    Instrumentator().instrument(app).expose(app, include_in_schema=False)
    return app


app = create_app()
