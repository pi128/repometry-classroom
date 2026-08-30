"""Declarative base.

A naming convention is set on the metadata so that indexes, unique constraints,
and foreign keys get deterministic names. Without it, Postgres and SQLAlchemy
invent their own names independently, `alembic check` reports drift that is not
real, and dropping a constraint in a migration means looking up whatever name the
database happened to choose.
"""

from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase

NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
