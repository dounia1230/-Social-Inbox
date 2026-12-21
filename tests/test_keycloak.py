"""OAuth2 / Keycloak: the gateway as a resource server.

A real RSA key pair stands in for the Keycloak realm: tokens are signed RS256
exactly like Keycloak's, and the gateway checks them with the public key.
"""

import time

import jwt
import pytest
from common.config import Settings
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from gateway.auth import KeycloakVerifier
from gateway.main import create_app

from tests.conftest import TEST_SETTINGS

PRIVATE = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER = rsa.generate_private_key(public_exponent=65537, key_size=2048)
SETTINGS: Settings = TEST_SETTINGS.model_copy(update={"keycloak_enabled": True})
ISSUER = SETTINGS.keycloak_issuer


class FakeJwks:
    """Stands in for PyJWKClient: returns the realm's public key."""

    class _Key:
        key = PRIVATE.public_key()

    def get_signing_key_from_jwt(self, token):
        return self._Key()


def kc_token(roles=("agent",), key=PRIVATE, **overrides) -> str:
    now = int(time.time())
    claims = {
        "iss": ISSUER,
        "sub": "kc-123",
        "azp": SETTINGS.keycloak_client_id,
        "exp": now + 300,
        "iat": now,
        "email": "nadia@boutique.ma",
        "name": "Nadia K.",
        "preferred_username": "nadia",
        "realm_access": {"roles": list(roles)},
    }
    claims.update(overrides)
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": "test"})


@pytest.fixture
def client():
    app = create_app(SETTINGS, keycloak=KeycloakVerifier(SETTINGS, jwks_client=FakeJwks()))
    with TestClient(app) as c:
        yield c


def me(client, token):
    return client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})


def test_auth_config_exposes_keycloak(client):
    cfg = client.get("/api/v1/auth/config").json()["keycloak"]
    assert cfg == {"url": "http://localhost:8080", "realm": "social-inbox", "clientId": "social-inbox-web"}


def test_keycloak_agent_token_creates_the_user(client):
    r = me(client, kc_token(("agent",)))
    assert r.status_code == 200
    assert r.json()["role"] == "agent" and r.json()["email"] == "nadia@boutique.ma"


def test_keycloak_role_change_is_applied(client):
    assert me(client, kc_token(("agent",))).json()["role"] == "agent"
    assert me(client, kc_token(("admin", "agent"))).json()["role"] == "admin"


def test_token_signed_with_another_key_is_refused(client):
    assert me(client, kc_token(key=OTHER)).status_code == 401


def test_wrong_issuer_is_refused(client):
    assert me(client, kc_token(iss="http://evil.example/realms/social-inbox")).status_code == 401


def test_token_for_another_client_is_refused(client):
    assert me(client, kc_token(azp="another-app")).status_code == 401


def test_expired_token_is_refused(client):
    assert me(client, kc_token(exp=int(time.time()) - 10)).status_code == 401


def test_token_without_business_role_is_refused(client):
    assert me(client, kc_token(roles=("offline_access",))).status_code == 401


def test_keycloak_user_cannot_use_the_local_password_login(client):
    me(client, kc_token())
    r = client.post("/api/v1/auth/login", json={"email": "nadia@boutique.ma", "password": "!keycloak"})
    assert r.status_code == 401


def test_local_login_still_works_with_keycloak_enabled(client):
    r = client.post("/api/v1/auth/login", json={"email": "admin@test.ma", "password": "admin-pass"})
    assert me(client, r.json()["accessToken"]).json()["role"] == "admin"


def test_keycloak_tokens_refused_when_disabled():
    with TestClient(create_app(TEST_SETTINGS)) as c:
        assert c.get("/api/v1/auth/config").json() == {"keycloak": None}
        assert me(c, kc_token()).status_code == 401
