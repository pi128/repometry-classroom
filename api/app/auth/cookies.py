"""Cookie policy in one place.

Every cookie this application sets goes through here, so the security attributes
are decided once rather than at each call site. Getting `HttpOnly` right in three
places and wrong in the fourth is the normal way this goes wrong.
"""

from fastapi import Response

from app.config import Settings

# Sent only to the auth endpoints that need it, so it is absent from every other
# request the browser makes to us.
TXN_COOKIE = "sp29_oauth_txn"
TXN_COOKIE_PATH = "/api/auth"

# The session cookie is sent to every endpoint, so its path is the whole API.
SESSION_COOKIE = "sp29_session"


def _secure(settings: Settings) -> bool:
    """`Secure` everywhere except local development.

    Browsers disagree about whether a Secure cookie may be set over
    http://localhost. Rather than depend on which browser a teammate happens to
    use, this is an explicit consequence of APP_ENV -- and it is the only place
    the exception exists.
    """
    return not settings.is_dev


def set_txn_cookie(response: Response, settings: Settings, txn: str) -> None:
    response.set_cookie(
        TXN_COOKIE,
        txn,
        max_age=settings.oauth_state_ttl_seconds,
        httponly=True,
        secure=_secure(settings),
        samesite="lax",
        path=TXN_COOKIE_PATH,
    )


def clear_txn_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        TXN_COOKIE,
        httponly=True,
        secure=_secure(settings),
        samesite="lax",
        path=TXN_COOKIE_PATH,
    )


def set_session_cookie(response: Response, settings: Settings, token: str) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=settings.session_ttl_days * 24 * 60 * 60,
        httponly=True,
        secure=_secure(settings),
        samesite="lax",
        path="/",
    )


def clear_session_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        SESSION_COOKIE,
        httponly=True,
        secure=_secure(settings),
        samesite="lax",
        path="/",
    )
