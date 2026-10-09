"""The token must be unreadable in the database and readable in the process.

The test that matters most here is the last one: it reads the raw bytes back out
of Postgres and asserts the plaintext token is not in them. Every other test in
this file could pass while the column still held something recoverable.
"""

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.crypto import (
    ConfigurationError,
    TokenDecryptionError,
    decrypt_token,
    encrypt_token,
    get_fernet,
    reset_fernet_cache,
)
from app.models import GithubActor, User

TOKEN = "gho_16C7e42F292c6912E7710c838347Ae178B4a"


def test_round_trip() -> None:
    assert decrypt_token(encrypt_token(TOKEN)) == TOKEN


def test_ciphertext_does_not_contain_the_token() -> None:
    ciphertext = encrypt_token(TOKEN)
    assert TOKEN.encode() not in ciphertext
    assert ciphertext != TOKEN.encode()


def test_same_token_encrypts_differently_each_time() -> None:
    """Fernet includes a random IV.

    Without this, two rows with identical ciphertext would reveal that two users
    hold the same token -- and a demo screenshot of the table would leak that
    fact even though the token itself stayed secret.
    """
    assert encrypt_token(TOKEN) != encrypt_token(TOKEN)


def test_decryption_fails_with_a_different_key(monkeypatch: pytest.MonkeyPatch) -> None:
    ciphertext = encrypt_token(TOKEN)
    monkeypatch.setenv("TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode())
    from app.config import get_settings

    get_settings.cache_clear()
    reset_fernet_cache()
    with pytest.raises(TokenDecryptionError):
        decrypt_token(ciphertext)


def test_tampered_ciphertext_is_rejected() -> None:
    """Fernet is authenticated, so a modified row fails loudly.

    The alternative -- unauthenticated encryption -- would decrypt to garbage that
    we would then send to GitHub as a credential.
    """
    ciphertext = bytearray(encrypt_token(TOKEN))
    ciphertext[-1] ^= 0x01
    with pytest.raises(TokenDecryptionError):
        decrypt_token(bytes(ciphertext))


def test_missing_key_gives_an_actionable_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TOKEN_ENCRYPTION_KEY", raising=False)
    from app.config import get_settings

    get_settings.cache_clear()
    reset_fernet_cache()
    with pytest.raises(ConfigurationError) as excinfo:
        get_fernet()
    message = str(excinfo.value)
    assert "TOKEN_ENCRYPTION_KEY" in message
    assert "Fernet.generate_key()" in message, "the error should say how to fix it"


def test_malformed_key_gives_an_actionable_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The realistic mistake: pasting the key with a trailing newline or quotes."""
    monkeypatch.setenv("TOKEN_ENCRYPTION_KEY", "not-a-real-fernet-key")
    from app.config import get_settings

    get_settings.cache_clear()
    reset_fernet_cache()
    with pytest.raises(ConfigurationError) as excinfo:
        get_fernet()
    assert "url-safe base64" in str(excinfo.value)


async def test_token_is_unreadable_in_the_database(db_session: AsyncSession) -> None:
    """Read the raw column back out of Postgres and look for the token.

    This is the assertion the whole module exists to satisfy. It goes through the
    real column type rather than checking the return value of encrypt_token,
    because a mapping mistake -- storing the wrong attribute, or a column typed
    as text that silently coerces -- would leave the plaintext on disk while
    every other test in this file still passed.
    """
    actor = GithubActor(github_node_id="NODE_CRYPTO", login="octocat")
    db_session.add(actor)
    await db_session.flush()
    db_session.add(User(github_actor_id=actor.id, access_token_encrypted=encrypt_token(TOKEN)))
    await db_session.flush()

    raw = await db_session.scalar(
        text("SELECT access_token_encrypted FROM users WHERE github_actor_id = :a"),
        {"a": actor.id},
    )
    assert raw is not None
    assert TOKEN.encode() not in bytes(raw)
    assert decrypt_token(bytes(raw)) == TOKEN, "and it must still be recoverable"
