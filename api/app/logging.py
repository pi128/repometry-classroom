"""Structured logging with redaction performed by the formatter.

The requirement is that secrets cannot reach the logs, and "remember not to log
the token" is not a mechanism -- it fails the first time someone logs an exception
whose repr happens to contain a request header. Redaction therefore happens in a
structlog processor that every log record passes through, including records
emitted by third-party libraries via the standard library.

Two rules are applied to every record:

1. Any key whose name looks sensitive has its value replaced outright, whatever
   the value is. This catches a token that does not match any pattern.
2. Any string value, at any depth, has token-shaped substrings replaced. This
   catches a token embedded in a sentence, a URL, or an exception message.
"""

import logging
import re
import sys
from collections.abc import MutableMapping
from typing import Any, TextIO
from urllib.parse import unquote_plus

import structlog

REDACTED = "***REDACTED***"

# Key names whose values are replaced regardless of content.
SENSITIVE_KEYS = frozenset(
    {
        "code",
        "state",
        "code_verifier",
        "access_token",
        "authorization",
        "client_secret",
        "cookie",
        "github_client_secret",
        "password",
        "refresh_token",
        "session",
        "session_secret",
        "set-cookie",
        "token",
        "token_encryption_key",
    }
)

# Token shapes we know how to recognise inside free text.
_PATTERNS: tuple[re.Pattern[str], ...] = (
    # GitHub tokens: ghp_ (classic PAT), gho_ (OAuth), ghu_ (user-to-server),
    # ghs_ (server-to-server), ghr_ (refresh), github_pat_ (fine-grained).
    re.compile(r"gh[pousr]_[A-Za-z0-9]{16,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    # Authorization header values, however they were stringified.
    re.compile(r"(?i)\b(bearer|token|basic)\s+[A-Za-z0-9._\-=+/]{8,}"),
    # Credentials embedded in a connection URL: scheme://user:password@host
    re.compile(r"(?<=://)([^:/@\s]+):([^@/\s]+)(?=@)"),
)


_QUERY_PARAMETER = re.compile(r"([?&])([^=&#\s]+)=([^&#\s\"']*)")


def _scrub_query_parameter(match: re.Match[str]) -> str:
    key = unquote_plus(match[2]).lower()
    if key in SENSITIVE_KEYS:
        return f"{match[1]}{match[2]}={REDACTED}"
    return match[0]


def _scrub_text(value: str) -> str:
    value = _QUERY_PARAMETER.sub(_scrub_query_parameter, value)
    for pattern in _PATTERNS:
        if pattern.pattern.endswith("(?=@)"):
            value = pattern.sub(rf"\1:{REDACTED}", value)
        else:
            value = pattern.sub(REDACTED, value)
    return value


def _scrub(value: Any, *, key: str | None = None) -> Any:
    if key is not None and key.lower() in SENSITIVE_KEYS:
        return REDACTED
    if isinstance(value, str):
        return _scrub_text(value)
    if isinstance(value, dict):
        return {k: _scrub(v, key=str(k)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        scrubbed = [_scrub(item) for item in value]
        return type(value)(scrubbed) if isinstance(value, tuple) else scrubbed
    return value


def redact_processor(
    logger: Any, method_name: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    """structlog processor. Applied to every record, including stdlib ones."""
    return {key: _scrub(value, key=str(key)) for key, value in event_dict.items()}


def configure_logging(app_env: str = "dev", stream: TextIO | None = None) -> None:
    """Install structlog and route standard library logging through it.

    Development gets human-readable console output; anywhere else gets JSON, so
    the deployed app produces lines a log aggregator can parse.

    ``stream`` exists so the redaction tests can assert against the bytes the
    formatter actually produces. Relying on process stderr made them depend on
    pytest capture ordering, and a capture that silently returned nothing made
    every assertion of the form "the token is absent" pass vacuously.
    """
    stream = stream if stream is not None else sys.stderr
    renderer: structlog.types.Processor = (
        structlog.dev.ConsoleRenderer(colors=getattr(stream, "isatty", lambda: False)())
        if app_env == "dev"
        else structlog.processors.JSONRenderer()
    )

    shared: list[structlog.types.Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
        # Redaction runs last, so it also sees text added by the processors above
        # -- notably the rendered traceback from format_exc_info.
        redact_processor,
    ]

    structlog.configure(
        processors=[*shared, structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=shared,
        processors=[structlog.stdlib.ProcessorFormatter.remove_processors_meta, renderer],
    )
    handler = logging.StreamHandler(stream)
    handler.setFormatter(formatter)

    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(logging.INFO)

    # Uvicorn installs its own handlers; make them defer to ours so access logs
    # are redacted too.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        stdlib_logger = logging.getLogger(name)
        stdlib_logger.handlers = []
        stdlib_logger.propagate = True
