"""Password hashing (bcrypt) and JWT creation / verification."""

from datetime import UTC, datetime, timedelta

import bcrypt
import jwt


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, password_hash: str) -> bool:
    return bcrypt.checkpw(password.encode(), password_hash.encode())


def create_access_token(
    user_id: str, role: str, secret: str, algorithm: str, expire_minutes: int
) -> str:
    now = datetime.now(UTC)
    payload = {
        "sub": user_id,
        "role": role,
        "iat": now,
        "exp": now + timedelta(minutes=expire_minutes),
    }
    return jwt.encode(payload, secret, algorithm=algorithm)


class InvalidToken(Exception):
    """Token missing, expired, tampered with or malformed."""


def decode_access_token(token: str, secret: str, algorithm: str) -> dict:
    try:
        # `algorithms` is a whitelist: a token signed with "none" is refused.
        return jwt.decode(
            token, secret, algorithms=[algorithm], options={"require": ["exp", "sub"]}
        )
    except jwt.PyJWTError as exc:
        raise InvalidToken(str(exc)) from exc
