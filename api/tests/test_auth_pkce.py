"""S256 binds code redemption to the browser transaction, without storing a verifier."""

import base64
import hashlib
import re
from urllib.parse import parse_qs

import httpx
import respx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.cookies import TXN_COOKIE
from tests.test_auth_callback import VIEWER, finish
from tests.test_auth_login import authorize_params


@respx.mock
async def test_login_and_exchange_use_matching_s256_pkce(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    login = await client.get("/api/auth/login")
    params = authorize_params(login)
    assert params.get("code_challenge_method") == ["S256"]
    challenge = params["code_challenge"][0]
    state = params["state"][0]
    txn = login.cookies[TXN_COOKIE]
    stored = list((await db_session.execute(text("SELECT * FROM oauth_states"))).mappings())
    token_route = respx.post("https://github.com/login/oauth/access_token").respond(
        200, json={"access_token": "synthetic-access", "scope": "read:user"}
    )
    respx.get("https://api.github.com/user").respond(200, json=VIEWER)
    assert (await finish(client, state, txn)).status_code == 302
    fields = parse_qs(token_route.calls[0].request.content.decode())
    verifier = fields["code_verifier"][0]
    assert re.fullmatch(r"[A-Za-z0-9_-]{43,128}", verifier)
    assert verifier != txn and verifier != state
    expected = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    )
    assert challenge == expected
    assert verifier not in login.headers["location"]
    assert verifier not in repr(stored)
    assert txn not in repr(stored)
    assert await db_session.scalar(text("SELECT count(*) FROM oauth_states")) == 0
    assert (await finish(client, state, txn)).status_code == 400
    assert token_route.call_count == 1


async def test_new_browser_transaction_has_a_fresh_challenge(client: httpx.AsyncClient) -> None:
    first = authorize_params(await client.get("/api/auth/login"))
    second = authorize_params(await client.get("/api/auth/login"))
    assert first.get("code_challenge") and first["code_challenge"] != second["code_challenge"]
