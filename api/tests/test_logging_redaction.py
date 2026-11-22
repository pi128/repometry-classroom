"""Redaction is the formatter's job, not the caller's.

Each test below logs a secret the way it would realistically leak, and asserts it
does not appear in the output. Tests are written against the rendered line, not
against the helper functions, because the rendered line is what actually reaches
a file.
"""

import io
import logging

import pytest
import structlog

from app.logging import REDACTED, configure_logging

TOKEN = "gho_16C7e42F292c6912E7710c838347Ae178B4a"
FINE_GRAINED = "github_pat_11ABCDEFG0abcdefghijkl_ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"


@pytest.fixture
def logs() -> io.StringIO:
    """Configure logging to write into a buffer we own.

    Asserting against process stderr made these tests depend on pytest capture
    ordering; when the capture came back empty, every "the token is absent"
    assertion passed without testing anything.
    """
    stream = io.StringIO()
    configure_logging(app_env="prod", stream=stream)
    return stream


def test_token_in_message_is_redacted(logs: io.StringIO) -> None:
    structlog.get_logger().info(f"exchanged code for {TOKEN}")
    err = logs.getvalue()
    assert TOKEN not in err
    assert REDACTED in err


def test_token_in_a_field_value_is_redacted(logs: io.StringIO) -> None:
    structlog.get_logger().info("github call", header=f"Bearer {TOKEN}")
    err = logs.getvalue()
    assert TOKEN not in err


def test_sensitive_key_is_redacted_whatever_the_value(logs: io.StringIO) -> None:
    """A value that matches no pattern is still redacted if the key is sensitive."""
    structlog.get_logger().info("session created", session_secret="hunter2")
    err = logs.getvalue()
    assert "hunter2" not in err
    assert REDACTED in err


def test_nested_structures_are_redacted(logs: io.StringIO) -> None:
    structlog.get_logger().info(
        "sync failed",
        context={"attempts": [{"authorization": f"token {TOKEN}"}]},
    )
    err = logs.getvalue()
    assert TOKEN not in err


def test_fine_grained_pat_is_redacted(logs: io.StringIO) -> None:
    structlog.get_logger().info("using %s", FINE_GRAINED)
    err = logs.getvalue()
    assert FINE_GRAINED not in err


def test_database_password_in_a_url_is_redacted(logs: io.StringIO) -> None:
    structlog.get_logger().info("connecting to postgresql+psycopg://sp29:s3cr3t@db:5432/x")
    err = logs.getvalue()
    assert "s3cr3t" not in err
    assert "sp29" in err, "the username is not a secret and should survive"


def test_traceback_text_is_redacted(logs: io.StringIO) -> None:
    """The realistic leak: nobody logs the token, an exception carries it.

    format_exc_info renders the traceback into the event dict before redaction
    runs, which is the only reason this case is covered at all.
    """
    try:
        raise ValueError(f"bad credentials for {TOKEN}")
    except ValueError:
        structlog.get_logger().exception("github request failed")
    err = logs.getvalue()
    assert TOKEN not in err


def test_stdlib_logging_is_redacted_too(logs: io.StringIO) -> None:
    """Third-party libraries log through the standard library, not structlog.

    httpx, sqlalchemy, and uvicorn all do this, so redaction that only covered
    structlog calls would cover almost none of the real risk.
    """
    logging.getLogger("httpx").warning("retrying with %s", TOKEN)
    err = logs.getvalue()
    assert TOKEN not in err


def test_ordinary_content_is_untouched(logs: io.StringIO) -> None:
    """Redaction that eats normal fields makes logs useless and gets turned off."""
    structlog.get_logger().info("sync finished", repository="pallets/flask", pull_requests=512)
    err = logs.getvalue()
    assert "pallets/flask" in err
    assert "512" in err
    assert REDACTED not in err


@pytest.mark.parametrize(
    "query",
    [
        "code=synthetic-code&state=synthetic-state",
        "c%6fde=synthetic%2Dcode&st%61te=synthetic%2Dstate",
        "CODE=synthetic-code&STATE=synthetic-state",
    ],
)
def test_oauth_callback_query_is_redacted(logs: io.StringIO, query: str) -> None:
    logging.getLogger("uvicorn.access").info(
        '%s - "%s %s HTTP/%s" %d',
        "127.0.0.1",
        "GET",
        f"/api/auth/callback?{query}&page=2",
        "1.1",
        302,
    )
    rendered = logs.getvalue()
    assert "synthetic" not in rendered
    assert REDACTED in rendered
    assert "page=2" in rendered
