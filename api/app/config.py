"""Application settings.

Every secret arrives through the environment. Nothing here has a usable default,
because a default that happens to work in development is how a placeholder secret
reaches production.
"""

import json
from functools import lru_cache
from typing import Any, Literal

from pydantic import PostgresDsn, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        # pydantic-settings JSON-decodes complex fields inside the environment
        # source, before any field validator runs -- so a comma-separated
        # CORS_ORIGINS raised a parse error that our validator never saw.
        # Decoding is handled by the validator below instead.
        enable_decoding=False,
    )

    app_env: Literal["dev", "test", "prod"] = "dev"

    # Required. There is no fallback and no SQLite path: we depend on Postgres
    # upsert semantics for idempotent syncs, so development runs on Postgres too.
    database_url: PostgresDsn

    # Browser origins allowed to call this API with credentials.
    cors_origins: list[str] = ["http://localhost:5173"]

    # Where the browser is sent after a completed sign-in, and the callback URL
    # registered with the OAuth App. A GitHub OAuth App allows exactly one
    # callback, so localhost and a deployed instance need separate apps.
    frontend_url: str = "http://localhost:5173"
    github_callback_url: str = "http://localhost:8000/api/auth/callback"

    # An in-flight sign-in is short-lived. Ten minutes is long enough for someone
    # to read GitHub's consent screen and short enough that an abandoned attempt
    # is not sitting in the table an hour later.
    oauth_state_ttl_seconds: int = 600

    # Fixed-window limit per client IP on our own auth endpoints.
    auth_rate_limit_per_minute: int = 10

    # Still optional here; the startup check that promotes them arrives with the
    # callback, so that every commit before it runs on a machine which has not
    # registered an OAuth App yet.
    github_client_id: str | None = None
    github_client_secret: str | None = None
    session_secret: str | None = None
    token_encryption_key: str | None = None

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _parse_origins(cls, value: Any) -> Any:
        """Accept a comma-separated list as well as a JSON array.

        A .env file is read by the shell as often as by pydantic, and the shell
        strips the quotes off `CORS_ORIGINS=["http://localhost:5173"]`, leaving
        `[http://localhost:5173]` -- which is not JSON, so startup fails with a
        parse error that points at the wrong thing. Comma-separated survives both
        readers, so that is the documented form.
        """
        if not isinstance(value, str):
            return value
        text = value.strip()
        if text.startswith("["):
            return json.loads(text)
        return [origin.strip() for origin in text.split(",") if origin.strip()]

    @property
    def is_dev(self) -> bool:
        return self.app_env == "dev"


@lru_cache
def get_settings() -> Settings:
    """Cached accessor. FastAPI dependencies and startup code both use this."""
    return Settings()
