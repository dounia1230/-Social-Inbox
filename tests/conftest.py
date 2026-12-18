"""Shared fixtures: an api-gateway running on in-memory SQLite, plus ready tokens."""

import pytest
from common.config import Settings
from fastapi.testclient import TestClient
from gateway.main import create_app

TEST_SETTINGS = Settings(
    database_url="sqlite://",
    jwt_secret="test-secret-with-at-least-32-bytes!!",
    cors_origins="http://localhost:3000",
    seed_admin_email="admin@test.ma",
    seed_admin_password="admin-pass",
    seed_agent_email="agent@test.ma",
    seed_agent_password="agent-pass",
)


@pytest.fixture
def app():
    return create_app(TEST_SETTINGS)


@pytest.fixture
def client(app):
    # `with` runs the lifespan: tables + seed users are created.
    with TestClient(app) as c:
        yield c


def login(client: TestClient, email: str, password: str) -> str:
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["accessToken"]


@pytest.fixture
def admin_token(client) -> str:
    return login(client, "admin@test.ma", "admin-pass")


@pytest.fixture
def agent_token(client) -> str:
    return login(client, "agent@test.ma", "agent-pass")
