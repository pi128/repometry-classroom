"""OAuth endpoints.

Read-only access: the only scope requested is `read:user`. Reading public
repository data needs no repository scope at all, and `public_repo` -- the obvious
thing to ask for -- is a *write* scope. See ADR 0003.
"""

from typing import Annotated
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.cookies import set_txn_cookie
from app.auth.ratelimit import enforce_rate_limit
from app.auth.state import create_pending_auth, purge_expired
from app.config import Settings, get_settings
from app.crypto import ConfigurationError
from app.db import get_session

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
            # We have nothing to offer someone without a GitHub account, so do not
            # send them through a sign-up flow that ends where it started.
            "allow_signup": "false",
        }
    )
    response = RedirectResponse(f"{GITHUB_AUTHORIZE_URL}?{query}", status_code=302)
    set_txn_cookie(response, settings, pending.txn)
    return response
