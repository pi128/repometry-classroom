"""In-flight OAuth authorization attempts.

One row per click of "Sign in with GitHub", deleted the moment it is used.

Two secrets, both stored as SHA-256 rather than in the clear:

`state`   travels through GitHub and comes back as a query parameter.
`txn`     never leaves our own domain -- it goes out as a short-lived cookie and
          comes back on the callback request.

Requiring both is what makes the callback safe. A `state` on its own is a value an
attacker can obtain by starting their own sign-in, and replaying it would land the
victim in the attacker's account. The `txn` cookie binds the callback to the same
browser that began the flow, which is what "bound to the pre-auth session" means.
"""

from datetime import datetime

from sqlalchemy import DateTime, Identity, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class OAuthState(Base):
    __tablename__ = "oauth_states"

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)

    state_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    txn_hash: Mapped[str] = mapped_column(String(64))

    # Where to send the browser after a successful sign-in. Validated against an
    # allowlist before use; an open redirect here would turn our sign-in page into
    # a phishing convenience.
    redirect_to: Mapped[str | None] = mapped_column(String(1024), default=None)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
