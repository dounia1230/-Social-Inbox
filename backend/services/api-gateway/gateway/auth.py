"""Token verification for the api-gateway (OAuth2 resource server).

Two kinds of access tokens are accepted:

1. Local tokens (HS256), issued by POST /auth/login with the shared secret.
2. Keycloak tokens (RS256), issued by the Keycloak realm after the OAuth2
   Authorization Code + PKCE flow. The gateway never sees the password: it
   checks the signature with the realm's public keys (JWKS), the issuer, the
   client (azp) and the expiry, then reads the realm roles admin / agent.

Either way the result is the same: a local User row, whose role is the one
used by every permission check.
"""

import jwt
from common.config import Settings
from common.roles import Role
from common.security import InvalidToken, decode_access_token
from sqlalchemy import select
from sqlalchemy.orm import Session

from gateway.models import User


class KeycloakVerifier:
    def __init__(self, settings: Settings, jwks_client=None):
        self.s = settings
        # PyJWKClient downloads and caches the realm's public keys
        self.jwks = jwks_client or jwt.PyJWKClient(settings.keycloak_jwks_url, cache_keys=True, lifespan=3600)

    def verify(self, token: str) -> dict:
        try:
            key = self.jwks.get_signing_key_from_jwt(token).key
            claims = jwt.decode(
                token,
                key,
                algorithms=["RS256"],
                issuer=self.s.keycloak_issuer,
                options={"require": ["exp", "iss", "sub"], "verify_aud": False},
            )
        except Exception as exc:  # bad signature, expired, wrong issuer, Keycloak unreachable...
            raise InvalidToken(str(exc)) from exc
        # A public client's access token is meant for that client: check azp
        if claims.get("azp") != self.s.keycloak_client_id:
            raise InvalidToken("token was issued for another client")
        return claims


def role_from_claims(claims: dict) -> Role:
    roles = set(claims.get("realm_access", {}).get("roles", []))
    if Role.ADMIN in roles:
        return Role.ADMIN
    if Role.AGENT in roles:
        return Role.AGENT
    raise InvalidToken("no admin or agent role in the token")


def is_local_token(token: str) -> bool:
    try:
        return jwt.get_unverified_header(token).get("alg") == "HS256"
    except jwt.PyJWTError:
        return False


def user_from_token(token: str, settings: Settings, db: Session, keycloak: KeycloakVerifier | None) -> User:
    """Return the active user behind a token, or raise InvalidToken."""
    if is_local_token(token):
        payload = decode_access_token(token, settings.jwt_secret, settings.jwt_algorithm)
        user = db.get(User, payload["sub"])
        # The role is read again from the database, not trusted from the token.
        if user is None or not user.is_active:
            raise InvalidToken("unknown or inactive user")
        return user

    if keycloak is None:
        raise InvalidToken("Keycloak tokens are not enabled")
    claims = keycloak.verify(token)
    role = role_from_claims(claims)
    email = (claims.get("email") or f"{claims.get('preferred_username', claims['sub'])}@keycloak").lower()

    # Keycloak is the source of truth: create or update the local user on the fly.
    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        user = User(
            email=email,
            name=claims.get("name") or claims.get("preferred_username") or email,
            role=role.value,
            password_hash="!keycloak",
        )  # "!..." is never a valid bcrypt hash
        db.add(user)
        db.commit()
    elif user.role != role.value:
        user.role = role.value
        db.commit()
    if not user.is_active:
        raise InvalidToken("inactive user")
    return user
