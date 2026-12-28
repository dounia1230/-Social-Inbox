"""Settings read from environment variables (and from .env in local runs).

One Settings class for every service keeps things simple: each service only
uses the fields it needs. Secrets never live in the code: the defaults below
are only for local development and the tests. In docker compose, the real
values come from .env.
"""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # --- Database (one PostgreSQL, one schema per service) ---
    database_url: str = "postgresql+psycopg://social:social@localhost:5432/social_inbox"

    # --- JWT (api-gateway) ---
    jwt_secret: str = "dev-only-change-me-in-env-file-32b"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 480  # one working day

    # Comma-separated list, e.g. "http://localhost:3000,http://127.0.0.1:3000"
    cors_origins: str = "http://localhost:3000"

    # --- Seed users created at start-up if they don't exist yet ---
    seed_admin_email: str = "admin@social-inbox.local"
    seed_admin_name: str = "Admin"
    seed_admin_password: str = "admin123"
    seed_agent_email: str = "agent@social-inbox.local"
    seed_agent_name: str = "Agent"
    seed_agent_password: str = "agent123"

    # --- Service-to-service ---
    # Every /internal/* route requires this key: only the gateway and the
    # worker know it, the browser never does.
    internal_api_key: str = "dev-internal-key"
    channel_url: str = "http://channel-service:8000"
    workflow_url: str = "http://workflow-service:8000"
    ml_url: str = "http://ml-inference-service:8000"
    draft_url: str = "http://draft-service:8000"
    dashboard_url: str = "http://dashboard-service:8000"
    redis_url: str = "redis://redis:6379/0"

    # --- ml-inference-service ---
    ml_api_key: str = "dev-ml-key"
    model_bundle_path: str = "models/bundle.joblib"
    drift_status_path: str = "reports/drift_status.json"

    # --- channel-service ---
    telegram_bot_token: str = ""
    gmail_credentials_path: str = "secrets/gmail_credentials.json"
    gmail_token_path: str = "secrets/gmail_token.json"
    gmail_managed_token_path: str = "gmail-auth/token.json"
    gmail_account: str = ""
    gmail_query: str = "in:inbox is:unread"
    poll_interval_seconds: int = 10
    clamav_host: str = "clamav"
    clamav_port: int = 3310
    # Fake channel: inject test messages without any external account.
    fake_channel_enabled: bool = True

    # --- draft-service ---
    ollama_url: str = "http://host.docker.internal:11434"
    ollama_model: str = "qwen3:8b"
    ollama_embed_model: str = "nomic-embed-text"
    kb_dir: str = "kb"

    # --- Keycloak (OAuth2 / OpenID Connect) ---
    # When enabled, the gateway also accepts access tokens issued by Keycloak
    # (RS256, checked with the realm's public keys). The local login stays available.
    keycloak_enabled: bool = False
    keycloak_public_url: str = "http://localhost:8080"  # as seen by the browser (token "iss")
    keycloak_internal_url: str = "http://keycloak:8080"  # as seen by the gateway (JWKS download)
    keycloak_realm: str = "social-inbox"
    keycloak_client_id: str = "social-inbox-web"

    @property
    def keycloak_issuer(self) -> str:
        return f"{self.keycloak_public_url.rstrip('/')}/realms/{self.keycloak_realm}"

    @property
    def keycloak_jwks_url(self) -> str:
        return f"{self.keycloak_internal_url.rstrip('/')}/realms/{self.keycloak_realm}/protocol/openid-connect/certs"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
