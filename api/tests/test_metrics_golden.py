"""Every metric over the recorded repository, against a reviewed golden file.

The golden file is regenerated only by `scripts/update_golden.py`, never by
this test. A golden file that writes itself proves nothing.
"""

import json

from sqlalchemy.ext.asyncio import AsyncSession

from tests.golden_support import GOLDEN_PATH, build_golden


async def test_metrics_over_the_recording_match_the_golden_file(
    db_session: AsyncSession,
) -> None:
    expected = json.loads(GOLDEN_PATH.read_text())
    actual = json.loads(json.dumps(await build_golden(db_session)))
    for key, metric in expected["metrics"].items():
        assert actual["metrics"][key]["samples"] == metric["samples"], key
        assert actual["metrics"][key]["counts"] == metric["counts"], key
        assert actual["metrics"][key]["summary"] == metric["summary"], key
        assert actual["metrics"][key]["share"] == metric["share"], key
    assert actual["overview"] == expected["overview"]
    assert actual["contributors"]["all_time_top"] == expected["contributors"]["all_time_top"]
    assert actual["contributors"]["window_people"] == expected["contributors"]["window_people"]
    assert actual == expected
