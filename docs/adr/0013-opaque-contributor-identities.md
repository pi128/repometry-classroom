# 13. Keyed contributor identities

Status: Accepted

Same-name anonymous contributors are separate people when their normalized commit emails differ. Hub counts and row keys need the same stable identity as the domain grouping; presentation names cannot provide it.

Expose a domain-separated HMAC-SHA256 identity for each actor ID or normalized anonymous email, using the existing required token encryption secret. HMAC prevents offline email guessing against a plain public digest without introducing a database migration or new secret. The input distinguishes actor and email identities. Neither raw email nor an unkeyed email hash is returned.

The identity is stable across repositories, windows, and process restarts while that secret remains unchanged. Key rotation changes public IDs and remounts rows, but leaves grouping and counts unchanged. This reuses key material for a separate, explicitly domain-separated purpose; a future independent identity key could remove that coupling if durable external IDs become a product requirement.
