"""Failures the GitHub client can raise.

Defined here rather than beside either client, because the OAuth client in
`app/auth/github.py` and the ingestion client both need to mean the same thing by
`TokenRevokedError`. Two definitions of it would let a caller catch one and be
surprised by the other.
"""


class GithubError(RuntimeError):
    """GitHub refused or failed a request, for a reason that is not revocation."""


class TokenRevokedError(GithubError):
    """GitHub reports the token is no longer valid.

    Raised on a 401 from any authenticated call. The user withdrew access, or an
    administrator did it for them. Never retried: retrying a revoked token is
    just a slower way to fail.
    """


class RateLimitExceededError(GithubError):
    """The hourly budget is spent. Carries when it refills."""

    def __init__(self, message: str, retry_at: float) -> None:
        super().__init__(message)
        self.retry_at = retry_at


class RetriesExhaustedError(GithubError):
    """A retryable failure kept failing. Carries the last status seen."""

    def __init__(self, message: str, attempts: int, last_status: int | None) -> None:
        super().__init__(message)
        self.attempts = attempts
        self.last_status = last_status
