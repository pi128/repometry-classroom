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


def _split_list(value: Any) -> Any:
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
    return [item.strip() for item in text.split(",") if item.strip()]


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

    # How long a browser stays signed in. Absolute, not sliding.
    session_ttl_days: int = 7

    # Below this many requests (or points) remaining, sync work stops so that
    # someone waiting on a page still has budget to spend.
    rate_limit_floor: int = 500

    # Periodic sync. Disabled in tests, where the scheduler would race the
    # assertions rather than help them.
    sync_enabled: bool = True
    sync_interval_minutes: int = 60
    #: Hard stop on pages per resource, so one enormous repository cannot run
    #: forever. Truncation is recorded in the run's stats, never silent.
    sync_max_pages: int = 50

    # Attempts per GitHub request, including the first, and the backoff shape
    # between them. Configurable so tests do not spend real seconds asleep.
    github_max_attempts: int = 5
    github_retry_base_seconds: float = 1.0
    github_retry_cap_seconds: float = 60.0

    # Bots GitHub types as ordinary users, so `is_bot` cannot catch them.
    # Matched case-insensitively against login. Typed bots need no entry.
    bot_logins: list[str] = ["pre-commit-ci", "codecov"]

    # Typed optional so that a missing value produces our own error message
    # naming the variable and how to obtain it, rather than a pydantic
    # validation dump. `require_auth_settings` below is what actually enforces
    # them, and `create_app` calls it at startup.
    github_client_id: str | None = None
    github_client_secret: str | None = None
    token_encryption_key: str | None = None

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _parse_origins(cls, value: Any) -> Any:
        return _split_list(value)

    @field_validator("bot_logins", mode="before")
    @classmethod
    def _parse_bot_logins(cls, value: Any) -> Any:
        return _split_list(value)

    @field_validator("bot_logins", mode="after")
    @classmethod
    def _lower_bot_logins(cls, value: list[str]) -> list[str]:
        return [login.lower() for login in value]

    @property
    def is_dev(self) -> bool:
        return self.app_env == "dev"


# Secrets that must be present before the application can serve a request, and
# how to obtain each one. Reported together rather than one per restart.
_REQUIRED_FOR_AUTH: dict[str, str] = {
    "github_client_id": ("Register an OAuth App at https://github.com/settings/developers"),
    "github_client_secret": ("Found alongside the client ID on the same OAuth App page"),
    "token_encryption_key": (
        'Generate with: python -c "from cryptography.fernet import Fernet; '
        'print(Fernet.generate_key().decode())"'
    ),
}


def require_auth_settings(settings: Settings) -> None:
    """Fail at startup if a secret the app needs is missing.

    All of them at once. Reporting the first missing variable, restarting, and
    being told about the next one is a worse morning than being handed the list.
    """
    missing = [name for name in _REQUIRED_FOR_AUTH if not getattr(settings, name)]
    if not missing:
        return
    lines = "\n".join(f"  {name.upper()} — {_REQUIRED_FOR_AUTH[name]}" for name in missing)
    raise MissingConfigurationError(
        f"Missing required configuration in .env:\n{lines}\n\n"
        "See README.md → Environment variables."
    )


class MissingConfigurationError(RuntimeError):
    """Startup cannot continue: a required secret is absent."""


@lru_cache
def get_settings() -> Settings:
    """Cached accessor. FastAPI dependencies and startup code both use this."""
    return Settings()
