"""OAuth endpoints.

Read-only access: the only scope requested is `read:user`. Reading public
repository data needs no repository scope at all, and `public_repo` -- the obvious
thing to ask for -- is a *write* scope. See ADR 0003.
"""

from datetime import UTC, datetime
from typing import Annotated
from urllib.parse import urlencode

import structlog
from fastapi import (
    APIRouter,
    Cookie,
    Depends,
    HTTPException,
    Query,
    Request,
    Response,
    status,
)
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.cookies import (
    SESSION_COOKIE,
    TXN_COOKIE,
    clear_session_cookie,
    clear_txn_cookie,
    set_session_cookie,
    set_txn_cookie,
)
from app.auth.github import GithubError, exchange_code, fetch_viewer
from app.auth.pkce import challenge_for_verifier, verifier_for_transaction
from app.auth.ratelimit import enforce_rate_limit
from app.auth.sessions import create_session, end_session
from app.auth.state import consume_pending_auth, create_pending_auth, purge_expired
from app.config import Settings, get_settings
from app.crypto import ConfigurationError, encrypt_token
from app.db import get_session
from app.models import User
from app.services.actors import upsert_actor

log = structlog.get_logger(__name__)

router = APIRouter(prefix="/api/auth", tags=["auth"])

GITHUB_AUTHORIZE_URL = "https://github.com/login/oauth/authorize"
SCOPES = "read:user"


def safe_redirect_target(redirect_to: str | None) -> str | None:
    """Accept only a path on our own frontend.

    An unchecked `redirect_to` turns our sign-in endpoint into an open redirect:
    a link that starts at our domain, shows GitHub's real consent screen, and
    lands the user on somebody else's page. Absolute URLs are refused outright,
    and so is a protocol-relative `//evil.example`, which is a path by the letter
    of the rule and a different origin in practice.
    """
    if not redirect_to:
        return None
    if not redirect_to.startswith("/") or redirect_to.startswith("//"):
        return None
    return redirect_to


@router.get("/login")
async def login(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    redirect_to: Annotated[str | None, Query()] = None,
) -> RedirectResponse:
    """Start the authorization code flow."""
    enforce_rate_limit("auth_login", request, settings.auth_rate_limit_per_minute)

    if not settings.github_client_id:
        raise ConfigurationError(
            "GITHUB_CLIENT_ID is not set. Register an OAuth App at "
            "https://github.com/settings/developers with callback "
            f"{settings.github_callback_url}"
        )

    await purge_expired(session)
    pending = await create_pending_auth(session, settings, safe_redirect_target(redirect_to))
    await session.commit()

    query = urlencode(
        {
            "client_id": settings.github_client_id,
            "redirect_uri": settings.github_callback_url,
            "scope": SCOPES,
            "state": pending.state,
            "code_challenge": challenge_for_verifier(verifier_for_transaction(pending.txn)),
            "code_challenge_method": "S256",
            # We have nothing to offer someone without a GitHub account, so do not
            # send them through a sign-up flow that ends where it started.
            "allow_signup": "false",
        }
    )
    response = RedirectResponse(f"{GITHUB_AUTHORIZE_URL}?{query}", status_code=302)
    set_txn_cookie(response, settings, pending.txn)
    return response


def _frontend_redirect(
    settings: Settings, path: str | None = None, **params: str
) -> RedirectResponse:
    base = settings.frontend_url.rstrip("/")
    target = f"{base}{path}" if path else base
    if params:
        target = f"{target}?{urlencode(params)}"
    return RedirectResponse(target, status_code=302)


@router.get("/callback")
async def callback(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    code: Annotated[str | None, Query()] = None,
    state: Annotated[str | None, Query()] = None,
    error: Annotated[str | None, Query()] = None,
    txn: Annotated[str | None, Cookie(alias=TXN_COOKIE)] = None,
) -> RedirectResponse:
    """Complete the authorization code flow.

    The state check comes first and rejects with 400. That is deliberate: an
    invalid state is not a user mistake to be shown a friendly page, it is a
    request that did not come from a sign-in we started.
    """
    enforce_rate_limit("auth_callback", request, settings.auth_rate_limit_per_minute)

    pending = await consume_pending_auth(session, state, txn)
    if pending is None:
        await session.commit()  # the consumed row, if there was one, stays consumed
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired sign-in attempt. Please start again.",
        )

    redirect_to = pending.redirect_to

    # The user pressed Cancel on GitHub's consent screen. Not an error.
    if error or not code:
        await session.commit()
        response = _frontend_redirect(settings, auth="denied")
        clear_txn_cookie(response, settings)
        return response

    try:
        assert txn is not None  # consume_pending_auth requires the bound cookie
        token = await exchange_code(settings, code, verifier=verifier_for_transaction(txn))
        viewer = await fetch_viewer(token.access_token)
    except GithubError as exc:
        # The message carries GitHub's own error text and no secret; the log
        # formatter redacts token-shaped strings regardless.
        log.warning("oauth_exchange_failed", reason=str(exc))
        await session.commit()
        response = _frontend_redirect(settings, auth="failed")
        clear_txn_cookie(response, settings)
        return response

    actor = await upsert_actor(
        session,
        node_id=viewer.node_id,
        login=viewer.login,
        avatar_url=viewer.avatar_url,
        is_bot=viewer.is_bot,
    )

    user = await session.scalar(select(User).where(User.github_actor_id == actor.id))
    if user is None:
        user = User(github_actor_id=actor.id)
        session.add(user)

    user.access_token_encrypted = encrypt_token(token.access_token)
    user.token_scopes = token.scope
    user.last_login_at = datetime.now(UTC)
    await session.flush()

    session_token = await create_session(session, settings, user)
    await session.commit()

    log.info("signed_in", login=viewer.login, scopes=token.scope)

    response = _frontend_redirect(settings, redirect_to)
    set_session_cookie(response, settings, session_token)
    clear_txn_cookie(response, settings)
    return response


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    token: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
) -> Response:
    """End the current session.

    Idempotent, and deliberately does not require a valid session: a browser
    holding an unknown or already-deleted cookie should still be able to get rid
    of it, and returning 401 here would leave it stuck with a cookie it cannot
    clear.

    POST rather than GET, and safe from cross-site submission because the session
    cookie is SameSite=Lax -- a cross-site form POST does not carry it, so an
    attacker cannot sign a user out by embedding a form. If the cookie ever
    becomes SameSite=None, this endpoint needs a token.
    """
    if token:
        await end_session(session, token)
        await session.commit()

    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    clear_session_cookie(response, settings)
    return response
