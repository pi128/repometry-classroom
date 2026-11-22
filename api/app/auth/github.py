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
from typing import Any

import httpx
import structlog

from app.config import Settings
from app.github.errors import GithubError, TokenRevokedError

__all__ = [
    "GithubError",
    "TokenRevokedError",
    "exchange_code",
    "fetch_viewer",
    "refresh_access_token",
]

log = structlog.get_logger(__name__)

ACCESS_TOKEN_URL = "https://github.com/login/oauth/access_token"
USER_URL = "https://api.github.com/user"

# Explicit, because httpx's default is no timeout at all and a hung GitHub
# connection would hold a worker open indefinitely.
TIMEOUT = httpx.Timeout(10.0, connect=5.0)


@dataclass(frozen=True)
class GithubToken:
    """What GitHub hands back for a code or a refresh token.

    `refresh_token` and `expires_in` are only present when the OAuth App has
    expiring tokens turned on. Then the access token dies eight hours after it
    is issued and the refresh token (good for six months, single use) is the
    only way to get another without sending the user back through sign-in.
    """

    access_token: str
    scope: str
    refresh_token: str | None = None
    expires_in: int | None = None


@dataclass(frozen=True)
class GithubViewer:
    node_id: str
    login: str
    avatar_url: str | None
    is_bot: bool


async def exchange_code(settings: Settings, code: str, *, verifier: str) -> GithubToken:
    """Trade an authorization code for an access token.

    GitHub answers this endpoint with **HTTP 200 even when it fails**, putting an
    `error` field in the body instead. Checking only the status code here would
    mean storing the string "None" as somebody's access token and discovering it
    at the first API call.
    """
    response = await _request(
        "POST",
        ACCESS_TOKEN_URL,
        headers={"Accept": "application/json"},
        data={
            "client_id": settings.github_client_id,
            "client_secret": settings.github_client_secret,
            "code": code,
            "code_verifier": verifier,
            "redirect_uri": settings.github_callback_url,
        },
    )

    return _read_token(response, what="token exchange")


async def refresh_access_token(settings: Settings, refresh_token: str) -> GithubToken:
    """Trade a refresh token for a new access token and a new refresh token.

    The old refresh token stops working once this succeeds, so the caller must
    store both new values. `bad_refresh_token` means the refresh token expired
    or was revoked: the user has to sign in again, which is what
    `TokenRevokedError` tells every caller.
    """
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            response = await client.post(
                ACCESS_TOKEN_URL,
                headers={"Accept": "application/json"},
                data={
                    "client_id": settings.github_client_id,
                    "client_secret": settings.github_client_secret,
                    "grant_type": "refresh_token",
                    "refresh_token": refresh_token,
                },
            )
    except httpx.HTTPError as exc:
        # Unlike sign-in, this runs inside a sync or a page load; a network
        # failure must read as "GitHub unreachable", not crash the caller.
        raise GithubError(f"token refresh could not reach GitHub: {type(exc).__name__}") from exc
    ok = response.status_code == httpx.codes.OK
    if ok and _object_payload(response).get("error") == "bad_refresh_token":
        raise TokenRevokedError("GitHub rejected the stored refresh token")
    return _read_token(response, what="token refresh")


def _read_token(response: httpx.Response, *, what: str) -> GithubToken:
    """Parse GitHub's token endpoint, which reports failure inside a 200."""
    if response.status_code != httpx.codes.OK:
        raise GithubError(f"{what} returned {response.status_code}")

    payload = _object_payload(response)
    if "error" in payload:
        # error_description is GitHub's text, not ours, and carries no secret.
        raise GithubError(
            f"{what} failed: {payload.get('error')} "
            f"({payload.get('error_description', 'no description')})"
        )

    token = payload.get("access_token")
    if not isinstance(token, str) or not token:
        raise GithubError(f"{what} returned no access_token")

    scope = payload.get("scope", "")
    if not isinstance(scope, str):
        raise GithubError(f"{what} returned invalid scope")

    refresh_token = payload.get("refresh_token")
    if refresh_token is not None and not isinstance(refresh_token, str):
        raise GithubError(f"{what} returned invalid refresh_token")

    expires_in = payload.get("expires_in")
    if expires_in is not None and (isinstance(expires_in, bool) or not isinstance(expires_in, int)):
        raise GithubError(f"{what} returned invalid expires_in")

    return GithubToken(
        access_token=token,
        scope=scope,
        refresh_token=refresh_token or None,
        expires_in=expires_in or None,
    )


async def fetch_viewer(access_token: str) -> GithubViewer:
    """Read the profile of the token's owner."""
    response = await _request(
        "GET",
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

    payload = _object_payload(response)
    if any(
        not isinstance(payload.get(key), str) or not payload[key] or len(payload[key]) > 255
        for key in ("node_id", "login")
    ):
        raise GithubError("GET /user returned invalid identity")
    # These bounds match GithubActor storage. Reject upstream corruption here
    # so the callback consumes state and redirects instead of failing in SQL.
    if payload.get("avatar_url") is not None and (
        not isinstance(payload["avatar_url"], str) or len(payload["avatar_url"]) > 1024
    ):
        raise GithubError("GET /user returned invalid avatar_url")
    if "type" in payload and not isinstance(payload["type"], str):
        raise GithubError("GET /user returned invalid type")
    return GithubViewer(
        node_id=payload["node_id"],
        login=payload["login"],
        avatar_url=payload.get("avatar_url"),
        is_bot=payload.get("type") == "Bot",
    )


async def _request(method: str, url: str, **kwargs: Any) -> httpx.Response:
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            return await client.request(method, url, **kwargs)
    except httpx.RequestError as exc:
        # Avoid retaining request URLs or bodies in the public failure message.
        raise GithubError("GitHub authentication request failed") from exc


def _object_payload(response: httpx.Response) -> dict[str, Any]:
    try:
        payload = response.json()
    except ValueError as exc:
        raise GithubError("GitHub authentication returned invalid JSON") from exc
    if not isinstance(payload, dict):
        raise GithubError("GitHub authentication returned a non-object payload")
    return payload
