"""The minimum GitHub client Phase 1 needs.

Two calls: exchange an authorization code for a token, and read the profile of
whoever that token belongs to. The rate limiter, ETag cache, and pagination that
Phase 2 requires are deliberately not here -- this client makes two requests per
sign-in and has no budget to manage.

What *is* here is the seam Phase 2 will build on: a 401 from GitHub means the
token no longer works, and that is raised as `TokenRevoked` rather than as a
generic HTTP error, so every caller handles it the same way.
"""

from dataclasses import dataclass

import httpx
import structlog

from app.config import Settings

log = structlog.get_logger(__name__)

ACCESS_TOKEN_URL = "https://github.com/login/oauth/access_token"
USER_URL = "https://api.github.com/user"

# Explicit, because httpx's default is no timeout at all and a hung GitHub
# connection would hold a worker open indefinitely.
TIMEOUT = httpx.Timeout(10.0, connect=5.0)


class GithubError(RuntimeError):
    """GitHub refused or failed a request for a reason that is not revocation."""


class TokenRevokedError(RuntimeError):
    """GitHub reports the token is no longer valid.

    Raised on a 401 from any authenticated call. The user withdrew access, or an
    administrator did it for them. The only correct response is to clear the
    stored token and ask them to sign in again.
    """


@dataclass(frozen=True)
class GithubToken:
    access_token: str
    scope: str


@dataclass(frozen=True)
class GithubViewer:
    node_id: str
    login: str
    avatar_url: str | None
    is_bot: bool


async def exchange_code(settings: Settings, code: str) -> GithubToken:
    """Trade an authorization code for an access token.

    GitHub answers this endpoint with **HTTP 200 even when it fails**, putting an
    `error` field in the body instead. Checking only the status code here would
    mean storing the string "None" as somebody's access token and discovering it
    at the first API call.
    """
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        response = await client.post(
            ACCESS_TOKEN_URL,
            headers={"Accept": "application/json"},
            data={
                "client_id": settings.github_client_id,
                "client_secret": settings.github_client_secret,
                "code": code,
                "redirect_uri": settings.github_callback_url,
            },
        )

    if response.status_code != httpx.codes.OK:
        raise GithubError(f"token exchange returned {response.status_code}")

    payload = response.json()
    if "error" in payload:
        # error_description is GitHub's text, not ours, and carries no secret.
        raise GithubError(
            f"token exchange failed: {payload.get('error')} "
            f"({payload.get('error_description', 'no description')})"
        )

    token = payload.get("access_token")
    if not token:
        raise GithubError("token exchange returned no access_token")

    return GithubToken(access_token=token, scope=payload.get("scope", ""))


async def fetch_viewer(access_token: str) -> GithubViewer:
    """Read the profile of the token's owner."""
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        response = await client.get(
            USER_URL,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )

    if response.status_code == httpx.codes.UNAUTHORIZED:
        raise TokenRevokedError("GitHub rejected the stored token")
    if response.status_code != httpx.codes.OK:
        raise GithubError(f"GET /user returned {response.status_code}")

    payload = response.json()
    return GithubViewer(
        node_id=payload["node_id"],
        login=payload["login"],
        avatar_url=payload.get("avatar_url"),
        is_bot=payload.get("type") == "Bot",
    )
