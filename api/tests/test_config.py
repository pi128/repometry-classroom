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
    reaches production. `require_auth_settings` is what refuses to start without
    them; this asserts the weaker but necessary property that none of them is
    quietly guessable.
    """
    monkeypatch.delenv("GITHUB_CLIENT_SECRET", raising=False)
    monkeypatch.delenv("TOKEN_ENCRYPTION_KEY", raising=False)
    settings = Settings(_env_file=None)
    assert settings.github_client_secret is None
    assert settings.token_encryption_key is None


def test_there_is_no_unused_session_secret() -> None:
    """Sessions are opaque random tokens stored as digests -- nothing is signed.

    SESSION_SECRET was in the original design and never acquired a use. An
    unused secret is a liability: someone eventually generates one, treats it as
    load-bearing, and is careful with the wrong value.
    """
    assert not hasattr(Settings(_env_file=None), "session_secret")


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


def test_startup_reports_every_missing_secret_at_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One restart, one complete list.

    Being told about the first missing variable, restarting, and being told
    about the next one is a worse morning than being handed all three.
    """
    from app.config import MissingConfigurationError, require_auth_settings

    monkeypatch.delenv("GITHUB_CLIENT_ID", raising=False)
    monkeypatch.delenv("GITHUB_CLIENT_SECRET", raising=False)
    monkeypatch.delenv("TOKEN_ENCRYPTION_KEY", raising=False)
    with pytest.raises(MissingConfigurationError) as excinfo:
        require_auth_settings(Settings(_env_file=None))

    message = str(excinfo.value)
    assert "GITHUB_CLIENT_ID" in message
    assert "GITHUB_CLIENT_SECRET" in message
    assert "TOKEN_ENCRYPTION_KEY" in message
    assert "settings/developers" in message, "and it should say where to get them"


def test_startup_fails_before_serving_a_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The app refuses to build, rather than 500ing on the first click."""
    from app.config import MissingConfigurationError
    from app.main import create_app

    monkeypatch.delenv("GITHUB_CLIENT_SECRET", raising=False)
    from app.config import get_settings

    get_settings.cache_clear()
    with pytest.raises(MissingConfigurationError):
        create_app()


def test_startup_passes_when_everything_is_configured() -> None:
    from app.config import require_auth_settings

    require_auth_settings(Settings(_env_file=None))


def test_bot_logins_are_comma_separated_and_case_insensitive(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.config import get_settings

    monkeypatch.setenv("BOT_LOGINS", " Pre-Commit-CI , renovate ,,")
    get_settings.cache_clear()
    assert get_settings().bot_logins == ["pre-commit-ci", "renovate"]


def test_bot_logins_default_names_the_untyped_bots(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.config import get_settings

    monkeypatch.delenv("BOT_LOGINS", raising=False)
    get_settings.cache_clear()
    assert get_settings().bot_logins == ["pre-commit-ci", "codecov"]
