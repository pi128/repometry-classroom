"""Application settings.

Every secret arrives through the environment. Nothing here has a usable default,
because a default that happens to work in development is how a placeholder secret
reaches production.
"""

from functools import lru_cache
from typing import Literal

from pydantic import PostgresDsn
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: Literal["dev", "test", "prod"] = "dev"

    # Required. There is no fallback and no SQLite path: we depend on Postgres
    # upsert semantics for idempotent syncs, so development runs on Postgres too.
    database_url: PostgresDsn

    # Browser origin allowed to call this API with credentials.
    cors_origins: list[str] = ["http://localhost:5173"]

    # Populated in Phase 1 (OAuth) and Phase 2 (token encryption). Optional today
    # so that Phase 0 runs without GitHub credentials; Phase 1 promotes each of
    # these to required and adds the startup check that proves they are set.
    github_client_id: str | None = None
    github_client_secret: str | None = None
    session_secret: str | None = None
    token_encryption_key: str | None = None

    @property
    def is_dev(self) -> bool:
        return self.app_env == "dev"


@lru_cache
def get_settings() -> Settings:
    """Cached accessor. FastAPI dependencies and startup code both use this."""
    return Settings()
