"""Encrypting the GitHub access token at rest.

Fernet (AES-128-CBC with an HMAC-SHA256 authentication tag) with the key supplied
by the environment. Every token stored in the `users` table is ciphertext; the
plaintext exists only in memory, for the duration of the request that uses it.

**What this protects against, precisely.** A database dump -- a stolen backup, a
misconfigured replica, a `pg_dump` in someone's Downloads folder, a screenshot of
a query result during a demo -- contains no usable tokens. That is a real and
common exposure, and it is the one we are buying protection from.

**What it does not protect against.** The key lives in the same environment as the
application. Anything that can run our code can read the key and decrypt every
token. Encryption at rest is not a defence against application compromise, and
the report should not imply that it is.

Key rotation is deliberately not implemented. Rotating means every user signs in
again, which for this application is one click and loses nothing -- their identity
and synced data are keyed on GitHub's node ID, not on the token. `MultiFernet`
would let old ciphertext keep working through a rotation; it is worth the twenty
lines only if re-authenticating every user ever becomes expensive, which it is not
here.
"""

import hashlib
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken

from app.config import get_settings


class ConfigurationError(RuntimeError):
    """A required secret is missing or malformed. Raised at use, not at import."""


class TokenDecryptionError(RuntimeError):
    """Stored ciphertext could not be decrypted.

    Distinct from GitHub reporting a token revoked. This one means the key
    changed, or the row was tampered with -- our problem, not the user's -- and
    the two must not be handled the same way.
    """


_GENERATE = (
    'python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"'
)


@lru_cache
def get_fernet() -> Fernet:
    key = get_settings().token_encryption_key
    if not key:
        raise ConfigurationError(
            "TOKEN_ENCRYPTION_KEY is not set. Generate one with:\n  " + _GENERATE
        )
    try:
        return Fernet(key.encode())
    except (ValueError, TypeError) as exc:
        raise ConfigurationError(
            "TOKEN_ENCRYPTION_KEY is not a valid Fernet key (it must be 32 "
            "url-safe base64-encoded bytes). Generate one with:\n  " + _GENERATE
        ) from exc


def encrypt_token(token: str) -> bytes:
    """Encrypt an access token for storage.

    Fernet includes a random IV, so encrypting the same token twice produces
    different ciphertext. That is a property worth having: without it, two rows
    holding identical ciphertext would tell an observer the two users share a
    token.
    """
    return get_fernet().encrypt(token.encode())


def decrypt_token(ciphertext: bytes) -> str:
    """Decrypt a stored access token.

    Fernet is authenticated, so tampered ciphertext fails here rather than
    decrypting to plausible garbage that we would then send to GitHub.
    """
    try:
        return get_fernet().decrypt(ciphertext).decode()
    except InvalidToken as exc:
        raise TokenDecryptionError(
            "stored token could not be decrypted; TOKEN_ENCRYPTION_KEY may have "
            "changed since it was written"
        ) from exc


def reset_fernet_cache() -> None:
    """Drop the cached key. Tests change TOKEN_ENCRYPTION_KEY between cases."""
    get_fernet.cache_clear()


def hash_secret(value: str) -> str:
    """SHA-256 hex digest, for secrets we store but must be able to look up.

    Used for session tokens and OAuth state. Plain SHA-256 rather than a password
    hash on purpose: these are 32 random bytes, so there is no dictionary to
    attack and a work factor would only slow down our own request path.
    """
    return hashlib.sha256(value.encode()).hexdigest()
