"""FastAPI dependencies: database session, current user, role checks.

Usage in a route:
    def route(user: User = Depends(get_current_user)): ...
    def admin_route(user: User = Depends(require_role(Role.ADMIN))): ...
"""

from collections.abc import Callable, Iterator

from common.config import Settings
from common.db import session_scope
from common.roles import Role
from common.security import InvalidToken, decode_access_token
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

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
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> User:
    if creds is None:
        raise NOT_AUTHENTICATED
    try:
        payload = decode_access_token(
            creds.credentials, settings.jwt_secret, settings.jwt_algorithm
        )
    except InvalidToken:
        raise NOT_AUTHENTICATED from None

    # The role is read again from the database, not trusted from the token:
    # a user whose role changed or who was deactivated loses access at once.
    user = db.get(User, payload["sub"])
    if user is None or not user.is_active:
        raise NOT_AUTHENTICATED
    return user


def require_role(*roles: Role) -> Callable[..., User]:
    """Dependency factory: only users whose role is in `roles` may call the route."""

    def checker(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="forbidden")
        return user

    return checker
