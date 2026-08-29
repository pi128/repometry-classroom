"""Migrations run against a real Postgres, never a mock.

These tests are the reason CI runs a Postgres service container. They are also
the reason there is no SQLite fallback: a migration that applies cleanly on SQLite
tells us nothing about whether it applies to the database we actually ship.
"""

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, text

from tests.conftest import TEST_DATABASE_URL

# psycopg 3 drives both the async engine the app uses and the plain sync engine
# these tests use for inspection, so the URL needs no rewriting.
SYNC_URL = TEST_DATABASE_URL


@pytest.fixture
def alembic_config(monkeypatch: pytest.MonkeyPatch) -> Config:
    monkeypatch.setenv("DATABASE_URL", TEST_DATABASE_URL)
    config = Config("alembic.ini")
    return config


def _drop_everything() -> None:
    engine = create_engine(SYNC_URL)
    with engine.begin() as connection:
        connection.execute(text("DROP SCHEMA public CASCADE"))
        connection.execute(text("CREATE SCHEMA public"))
    engine.dispose()


def test_migrations_apply_to_head(alembic_config: Config) -> None:
    """A clean database migrates to head and records the revision."""
    _drop_everything()
    command.upgrade(alembic_config, "head")

    engine = create_engine(SYNC_URL)
    with engine.connect() as connection:
        applied = connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
    engine.dispose()

    expected = ScriptDirectory.from_config(alembic_config).get_current_head()
    assert applied == expected


def test_migrations_are_a_single_linear_chain(alembic_config: Config) -> None:
    """Exactly one head.

    Two people adding a migration in the same week is the normal way a team gets
    a branched chain, and the failure only shows up on whoever migrates second.
    """
    heads = ScriptDirectory.from_config(alembic_config).get_heads()
    assert len(heads) == 1, f"expected one migration head, found {heads}"


def test_downgrade_returns_to_base(alembic_config: Config) -> None:
    """Every migration we write must be reversible."""
    _drop_everything()
    command.upgrade(alembic_config, "head")
    command.downgrade(alembic_config, "base")

    engine = create_engine(SYNC_URL)
    tables = set(inspect(engine).get_table_names())
    engine.dispose()
    assert tables <= {"alembic_version"}
