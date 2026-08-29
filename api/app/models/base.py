"""Declarative base.

Table definitions arrive in Phase 2 alongside the ingestion code that populates
them. Defining them now, before we know what the GitHub payloads actually contain,
would mean guessing at column types and then migrating away from the guesses.
"""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass
