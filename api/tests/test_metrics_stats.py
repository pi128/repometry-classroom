"""Percentiles, suppression, and the window every metric is measured in.

One percentile implementation serves the summary, every weekly bucket, and every
per-reviewer row, so it is checked against Postgres's own `percentile_cont` --
the definition the docs promise -- rather than against numbers worked out here.
"""

from datetime import UTC, date, datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.metrics.stats import MIN_SAMPLES, Summary, percentile, summarize
from app.metrics.window import Window, WindowError, week_start, weeks_in

NOW = datetime(2026, 8, 31, 12, 0, tzinfo=UTC)


def test_percentile_interpolates_linearly() -> None:
    assert percentile([1.0, 2.0, 3.0, 4.0], 0.5) == 2.5
    assert percentile([1.0, 2.0, 3.0, 4.0], 0.75) == 3.25
    assert percentile([7.0], 0.75) == 7.0


def test_percentile_rejects_nonsense() -> None:
    with pytest.raises(ValueError):
        percentile([], 0.5)
    with pytest.raises(ValueError):
        percentile([1.0], 1.5)


async def test_percentile_matches_postgres_percentile_cont(db_session: AsyncSession) -> None:
    values = [3.0, 1.0, 40.0, 7.0, 7.0, 2.5, 1000.0, 12.0]
    row = (
        await db_session.execute(
            text(
                "SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY v),"
                " percentile_cont(0.75) WITHIN GROUP (ORDER BY v)"
                " FROM unnest(CAST(:vals AS double precision[])) AS t(v)"
            ),
            {"vals": values},
        )
    ).one()
    ordered = sorted(values)
    assert percentile(ordered, 0.5) == pytest.approx(row[0])
    assert percentile(ordered, 0.75) == pytest.approx(row[1])


def test_four_items_are_suppressed_and_five_are_not() -> None:
    assert MIN_SAMPLES == 5
    assert summarize([1, 2, 3, 4]) == Summary(n=4, median=None, p75=None, suppressed=True)
    five = summarize([5, 1, 4, 2, 3])
    assert five == Summary(n=5, median=3.0, p75=4.0, suppressed=False)


def test_no_items_is_suppressed_not_an_error() -> None:
    assert summarize([]) == Summary(n=0, median=None, p75=None, suppressed=True)


def test_default_window_is_ninety_days_ending_now() -> None:
    window = Window.build(None, None, now=NOW)
    assert window.until == NOW
    assert window.since == NOW - timedelta(days=90)


def test_naive_datetimes_are_read_as_utc_and_offsets_normalised() -> None:
    window = Window.build(
        datetime(2026, 8, 1),
        datetime(2026, 8, 31, 7, 0, tzinfo=timezone(timedelta(hours=-5))),
        now=NOW,
    )
    assert window.since == datetime(2026, 8, 1, tzinfo=UTC)
    assert window.until == datetime(2026, 8, 31, 12, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("since", "until"),
    [
        (NOW, NOW),
        (NOW, NOW - timedelta(days=1)),
        (NOW - timedelta(days=731), NOW),
    ],
)
def test_bad_windows_are_refused(since: datetime, until: datetime) -> None:
    with pytest.raises(WindowError):
        Window.build(since, until, now=NOW)


def test_exactly_two_years_is_allowed() -> None:
    Window.build(NOW - timedelta(days=730), NOW, now=NOW)


def test_weeks_start_on_monday_in_utc() -> None:
    # Sunday 23:30 at -05:00 is Monday 04:30 UTC.
    sunday_evening_east_coast = datetime(2026, 8, 30, 23, 30, tzinfo=timezone(timedelta(hours=-5)))
    assert week_start(sunday_evening_east_coast) == date(2026, 8, 31)
    assert week_start(datetime(2026, 8, 30, 23, 30, tzinfo=UTC)) == date(2026, 8, 24)


def test_weeks_in_covers_every_week_touched_by_the_window() -> None:
    window = Window.build(
        datetime(2026, 8, 5, tzinfo=UTC), datetime(2026, 8, 24, tzinfo=UTC), now=NOW
    )
    # until is exclusive: 2026-08-24 00:00 is not inside, so that week is not listed.
    assert weeks_in(window) == [date(2026, 8, 3), date(2026, 8, 10), date(2026, 8, 17)]


@pytest.mark.parametrize(
    ("since", "until"),
    [
        (None, datetime(1, 1, 1, tzinfo=UTC)),
        (datetime(1, 1, 1, tzinfo=timezone(timedelta(hours=1))), NOW),
        (NOW, datetime(9999, 12, 31, 23, tzinfo=timezone(timedelta(hours=-2)))),
    ],
)
def test_unrepresentable_utc_windows_are_validation_errors(
    since: datetime | None, until: datetime
) -> None:
    with pytest.raises(WindowError):
        Window.build(since, until)


def test_final_representable_week_does_not_overflow() -> None:
    window = Window.build(datetime(9999, 12, 27, tzinfo=UTC), datetime.max.replace(tzinfo=UTC))
    assert weeks_in(window) == [date(9999, 12, 27)]
