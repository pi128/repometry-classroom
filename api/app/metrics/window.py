"""The time window a metric is measured in.

`[since, until)` on each metric's *closing* event: merged_at for cycle time,
closed_at for lead time, the review for turnaround. Weeks are ISO weeks in UTC,
because a team spread over time zones has no other week everyone agrees on.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

DEFAULT_DAYS = 90
MAX_SPAN = timedelta(days=730)


class WindowError(ValueError):
    """The requested window cannot be measured. The message is shown to the caller."""


def _utc(moment: datetime) -> datetime:
    # A naive datetime from a query string has no zone; UTC is the only reading
    # that does not depend on where the server happens to run.
    if moment.tzinfo is None:
        return moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC)


@dataclass(frozen=True)
class Window:
    since: datetime
    until: datetime

    @classmethod
    def build(
        cls, since: datetime | None, until: datetime | None, *, now: datetime | None = None
    ) -> Window:
        try:
            end = _utc(until) if until is not None else _utc(now or datetime.now(UTC))
            start = _utc(since) if since is not None else end - timedelta(days=DEFAULT_DAYS)
        except OverflowError as exc:
            raise WindowError("the window exceeds the supported UTC date range") from exc
        if start >= end:
            raise WindowError("since must be earlier than until")
        if end - start > MAX_SPAN:
            raise WindowError("the window may be at most two years long")
        return cls(since=start, until=end)


def week_start(moment: datetime) -> date:
    """The Monday (UTC) of the ISO week containing `moment`."""
    day = _utc(moment).date()
    return day - timedelta(days=day.weekday())


def weeks_in(window: Window) -> list[date]:
    """Every week the window touches, in order -- including weeks with no data."""
    first = week_start(window.since)
    last = week_start(window.until - timedelta(microseconds=1))
    weeks = []
    current = first
    while current <= last:
        weeks.append(current)
        if current == last:
            break
        current += timedelta(days=7)
    return weeks


def whole_weeks(window: Window) -> tuple[datetime, datetime] | None:
    """`[start, end)` covering only ISO weeks that lie wholly inside the window.

    `start` is the first Monday 00:00 UTC at or after `since`, `end` the last
    Monday 00:00 UTC at or before `until`. None when no whole week fits.
    """
    since, until = window.since, window.until
    monday = datetime.combine(week_start(since), datetime.min.time(), tzinfo=UTC)
    if (until - monday) < timedelta(days=7) and monday != since:
        return None
    start = monday if monday == since else monday + timedelta(days=7)
    end = datetime.combine(week_start(until), datetime.min.time(), tzinfo=UTC)
    return (start, end) if start < end else None
