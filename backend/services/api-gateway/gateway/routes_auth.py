"""POST /auth/login and GET /auth/me."""

from common.config import Settings
from common.security import create_access_token, verify_password
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from gateway.deps import get_current_user, get_db, get_settings_dep
from gateway.models import User
from gateway.schemas import LoginRequest, LoginResponse, UserOut

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=LoginResponse)
def login(
    body: LoginRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> LoginResponse:
    user = db.scalar(select(User).where(User.email == body.email.lower().strip()))
    # Same error whether the email or the password is wrong: we don't reveal
    # which accounts exist.
    # Keycloak users ("!keycloak" hash) can only sign in through Keycloak.
    if (
        user is None
        or not user.is_active
        or user.password_hash.startswith("!")
        or not verify_password(body.password, user.password_hash)
    ):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid_credentials")

    token = create_access_token(
        user.id,
        user.role,
        settings.jwt_secret,
        settings.jwt_algorithm,
        settings.jwt_expire_minutes,
    )
    return LoginResponse(access_token=token, user=UserOut.model_validate(user))


@router.get("/config")
def auth_config(settings: Settings = Depends(get_settings_dep)) -> dict:
    """Public: tells the frontend whether to show "Se connecter avec Keycloak"."""
    if not settings.keycloak_enabled:
        return {"keycloak": None}
    return {
        "keycloak": {
            "url": settings.keycloak_public_url,
            "realm": settings.keycloak_realm,
            "clientId": settings.keycloak_client_id,
        }
    }


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)) -> UserOut:
    return UserOut.model_validate(user)
