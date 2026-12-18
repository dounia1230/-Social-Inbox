"""Settings read from environment variables (and from .env in local runs).

Secrets never live in the code: the defaults below are only for local development
and the tests. In docker compose, the real values come from .env.
"""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Database (one PostgreSQL, one schema per service)
    database_url: str = "postgresql+psycopg://social:social@localhost:5432/social_inbox"

    # JWT
    jwt_secret: str = "dev-only-change-me-in-env-file-32b"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 480  # one working day

    # Comma-separated list, e.g. "http://localhost:3000,http://127.0.0.1:3000"
    cors_origins: str = "http://localhost:3000"

    # Seed users created at start-up if they don't exist yet
    seed_admin_email: str = "admin@social-inbox.local"
    seed_admin_name: str = "Admin"
    seed_admin_password: str = "admin123"
    seed_agent_email: str = "agent@social-inbox.local"
    seed_agent_name: str = "Agent"
    seed_agent_password: str = "agent123"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
