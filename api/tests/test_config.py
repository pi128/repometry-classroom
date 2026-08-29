import pytest
from pydantic import ValidationError

from app.config import Settings


def test_database_url_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    """A missing DATABASE_URL fails at startup, not at the first query."""
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(ValidationError) as excinfo:
        Settings(_env_file=None)
    assert "database_url" in str(excinfo.value)


def test_secrets_have_no_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    """No secret may carry a working default value.

    A default that happens to work in development is how a placeholder secret
    reaches production. Phase 1 promotes these to required; until then they must
    at least be empty rather than guessable.
    """
    monkeypatch.delenv("GITHUB_CLIENT_SECRET", raising=False)
    monkeypatch.delenv("SESSION_SECRET", raising=False)
    monkeypatch.delenv("TOKEN_ENCRYPTION_KEY", raising=False)
    settings = Settings(_env_file=None)
    assert settings.github_client_secret is None
    assert settings.session_secret is None
    assert settings.token_encryption_key is None


def test_rejects_non_postgres_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    """SQLite is not a supported development database.

    Idempotent syncs rely on Postgres upsert semantics. A dev/prod database split
    is exactly the kind of thing that works all semester and fails during the demo.
    """
    monkeypatch.setenv("DATABASE_URL", "sqlite+aiosqlite:///./dev.db")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_cors_origins_accepts_comma_separated(monkeypatch: pytest.MonkeyPatch) -> None:
    """The form a shell-sourced .env actually produces."""
    monkeypatch.setenv("CORS_ORIGINS", "http://localhost:5173,https://sp29.example")
    settings = Settings(_env_file=None)
    assert settings.cors_origins == ["http://localhost:5173", "https://sp29.example"]


def test_cors_origins_still_accepts_a_json_array(monkeypatch: pytest.MonkeyPatch) -> None:
    """Deployment platforms often set the value as JSON; both must work."""
    monkeypatch.setenv("CORS_ORIGINS", '["https://sp29.example"]')
    settings = Settings(_env_file=None)
    assert settings.cors_origins == ["https://sp29.example"]
