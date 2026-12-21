"""FastAPI dependencies: database session, current user, role checks.

Usage in a route:
    def route(user: User = Depends(get_current_user)): ...
    def admin_route(user: User = Depends(require_role(Role.ADMIN))): ...
"""

from collections.abc import Callable, Iterator

from common.config import Settings
from common.db import session_scope
from common.roles import Role
from common.security import InvalidToken
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from gateway.auth import user_from_token
from gateway.models import User

# auto_error=False: we raise our own 401 with the body the frontend expects.
bearer = HTTPBearer(auto_error=False)

NOT_AUTHENTICATED = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="not_authenticated",
    headers={"WWW-Authenticate": "Bearer"},
)


def get_settings_dep(request: Request) -> Settings:
    return request.app.state.settings


def get_db(request: Request) -> Iterator[Session]:
    yield from session_scope(request.app.state.session_factory)


def get_current_user(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> User:
    """Local JWT (HS256) or Keycloak JWT (RS256): see gateway/auth.py."""
    if creds is None:
        raise NOT_AUTHENTICATED
    try:
        return user_from_token(creds.credentials, settings, db, request.app.state.keycloak)
    except InvalidToken:
        raise NOT_AUTHENTICATED from None


def require_role(*roles: Role) -> Callable[..., User]:
    """Dependency factory: only users whose role is in `roles` may call the route."""

    def checker(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="forbidden")
        return user

    return checker
