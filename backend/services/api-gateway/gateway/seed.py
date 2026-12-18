"""Create the two demo accounts (admin, agent) if they don't exist yet.

Idempotent: running it at every start-up never creates duplicates and never
overwrites a password that was changed afterwards.
"""

from common.config import Settings
from common.roles import Role
from common.security import hash_password
from sqlalchemy import select
from sqlalchemy.orm import Session

from gateway.models import User


def seed_users(db: Session, settings: Settings) -> None:
    accounts = [
        (
            settings.seed_admin_email,
            settings.seed_admin_name,
            Role.ADMIN,
            settings.seed_admin_password,
        ),
        (
            settings.seed_agent_email,
            settings.seed_agent_name,
            Role.AGENT,
            settings.seed_agent_password,
        ),
    ]
    for email, name, role, password in accounts:
        email = email.lower().strip()
        if db.scalar(select(User).where(User.email == email)) is None:
            db.add(
                User(email=email, name=name, role=role.value, password_hash=hash_password(password))
            )
    db.commit()
