"""PKCE S256 bound to the existing 256-bit browser transaction secret.

Domain separation keeps the verifier distinct from the cookie and its stored
SHA-256 digest. Neither verifier nor raw cookie is stored in the database.
"""

import base64
import hashlib
import hmac


def _base64url(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def verifier_for_transaction(txn: str) -> str:
    return _base64url(hmac.digest(txn.encode("ascii"), b"sp29/oauth/pkce/v1", "sha256"))


def challenge_for_verifier(verifier: str) -> str:
    return _base64url(hashlib.sha256(verifier.encode("ascii")).digest())
