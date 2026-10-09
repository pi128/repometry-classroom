"""Regenerate tests/golden/pydantic-metrics.json.

    cd api && uv run python scripts/update_golden.py

Runs inside a transaction against TEST_DATABASE_URL and rolls it back, so it
leaves no rows behind. Review the diff before committing it: a changed golden
file means a formula changed, and the diff is the evidence of what moved.
"""

import asyncio
import json
import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from tests.golden_support import GOLDEN_PATH, build_golden


async def main() -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        sys.exit("set TEST_DATABASE_URL (source .env first)")
    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            transaction = await connection.begin()
            session = AsyncSession(bind=connection, join_transaction_mode="create_savepoint")
            try:
                golden = await build_golden(session)
            finally:
                await session.close()
                await transaction.rollback()
    finally:
        await engine.dispose()

    GOLDEN_PATH.parent.mkdir(exist_ok=True)
    GOLDEN_PATH.write_text(json.dumps(golden, indent=2, sort_keys=False) + "\n")
    summary = {k: v["summary"]["n"] for k, v in golden["metrics"].items()}
    print(f"wrote {GOLDEN_PATH}")
    print(f"  n per metric: {summary}")


asyncio.run(main())
