"""api-gateway: login, /auth/me, 401 cases, role checks, CORS, health and metrics."""

from datetime import UTC, datetime, timedelta

import jwt
from common.roles import Role
from fastapi import Depends
from gateway.deps import require_role
from gateway.main import API_PREFIX

from tests.conftest import TEST_SETTINGS


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# --- login ---------------------------------------------------------------


def test_login_returns_camelcase_token_and_user(client):
    r = client.post("/api/v1/auth/login", json={"email": "admin@test.ma", "password": "admin-pass"})
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"accessToken", "user"}  # camelCase, as in the API contract
    assert body["user"]["role"] == "admin"
    assert {"id", "name", "role"} <= set(body["user"])


def test_login_is_case_insensitive_on_email(client):
    r = client.post(
        "/api/v1/auth/login", json={"email": " Agent@Test.MA ", "password": "agent-pass"}
    )
    assert r.status_code == 200
    assert r.json()["user"]["role"] == "agent"


def test_login_wrong_password(client):
    r = client.post("/api/v1/auth/login", json={"email": "admin@test.ma", "password": "nope"})
    assert r.status_code == 401
    assert r.json() == {"detail": "invalid_credentials"}


def test_login_unknown_email_gives_same_error(client):
    r = client.post("/api/v1/auth/login", json={"email": "ghost@test.ma", "password": "x"})
    assert r.status_code == 401
    assert r.json() == {"detail": "invalid_credentials"}


def test_seed_is_idempotent(app, client):
    from gateway.models import User
    from gateway.seed import seed_users
    from sqlalchemy import func, select

    # The app already seeded at start-up; seeding again must not add anyone.
    with app.state.session_factory() as db:
        seed_users(db, TEST_SETTINGS)
        seed_users(db, TEST_SETTINGS)
        assert db.scalar(select(func.count()).select_from(User)) == 2


# --- /auth/me and 401 ----------------------------------------------------


def test_me_with_valid_token(client, agent_token):
    r = client.get("/api/v1/auth/me", headers=auth(agent_token))
    assert r.status_code == 200
    assert r.json()["role"] == "agent"


def test_me_without_token(client):
    r = client.get("/api/v1/auth/me")
    assert r.status_code == 401
    assert r.json() == {"detail": "not_authenticated"}


def test_me_with_expired_token(client):
    past = datetime.now(UTC) - timedelta(hours=1)
    token = jwt.encode({"sub": "u_x", "role": "admin", "exp": past}, TEST_SETTINGS.jwt_secret)
    r = client.get("/api/v1/auth/me", headers=auth(token))
    assert r.status_code == 401
    assert r.json() == {"detail": "not_authenticated"}


def test_me_with_token_signed_by_another_key(client, admin_token):
    payload = jwt.decode(admin_token, TEST_SETTINGS.jwt_secret, algorithms=["HS256"])
    forged = jwt.encode(payload, "attacker-key-attacker-key-attacker-key")
    r = client.get("/api/v1/auth/me", headers=auth(forged))
    assert r.status_code == 401


def test_role_in_token_is_not_trusted(app, client, agent_token):
    """An agent who edits the role in their token still can't pass an admin check."""
    payload = jwt.decode(agent_token, TEST_SETTINGS.jwt_secret, algorithms=["HS256"])
    payload["role"] = "admin"
    # Even re-signed with the right key, the role comes from the database.
    token = jwt.encode(payload, TEST_SETTINGS.jwt_secret)

    @app.get(f"{API_PREFIX}/_admin-only")
    def admin_only(user=Depends(require_role(Role.ADMIN))):
        return {"ok": True}

    r = client.get(f"{API_PREFIX}/_admin-only", headers=auth(token))
    assert r.status_code == 403
    assert r.json() == {"detail": "forbidden"}


def test_require_role_lets_admin_through(app, client, admin_token):
    @app.get(f"{API_PREFIX}/_admin-only-2")
    def admin_only(user=Depends(require_role(Role.ADMIN))):
        return {"ok": True}

    r = client.get(f"{API_PREFIX}/_admin-only-2", headers=auth(admin_token))
    assert r.status_code == 200


def test_deactivated_user_loses_access(app, client, agent_token):
    from gateway.models import User
    from sqlalchemy import select

    with app.state.session_factory() as db:
        user = db.scalar(select(User).where(User.email == "agent@test.ma"))
        user.is_active = False
        db.commit()
    r = client.get("/api/v1/auth/me", headers=auth(agent_token))
    assert r.status_code == 401


# --- CORS, health, metrics ----------------------------------------------


def test_cors_allows_frontend_origin(client):
    r = client.options(
        "/api/v1/auth/login",
        headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "POST"},
    )
    assert r.headers.get("access-control-allow-origin") == "http://localhost:3000"


def test_cors_refuses_other_origin(client):
    r = client.options(
        "/api/v1/auth/login",
        headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "POST"},
    )
    assert "access-control-allow-origin" not in r.headers


def test_health(client):
    assert client.get("/health").json() == {"status": "ok", "service": "api-gateway"}


def test_metrics_exposed(client):
    client.get("/health")
    r = client.get("/metrics")
    assert r.status_code == 200
    assert "http_requests_total" in r.text
