"""From samples to the report: summaries, weekly buckets, shares, per reviewer."""

from datetime import UTC, date, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.metrics.samples import MetricSamples, Sample
from app.metrics.service import METRIC_KEYS, compute_all, summarize_metric
from app.metrics.window import Window
from tests.metrics_factory import Builder

WINDOW = Window.build(
    datetime(2026, 8, 3, tzinfo=UTC), datetime(2026, 8, 17, tzinfo=UTC)
)  # two whole weeks


def at(day: int) -> datetime:
    return datetime(2026, 8, day, 12, tzinfo=UTC)


def test_weekly_buckets_cover_every_week_and_suppress_thin_ones() -> None:
    # Six samples in the first week, one in the second.
    samples = [Sample(f"#{i}", at(4), float(i)) for i in range(1, 7)] + [Sample("#7", at(11), 7.0)]
    result = summarize_metric("cycle_time", MetricSamples(samples), WINDOW)

    assert [w.week for w in result.weekly] == [date(2026, 8, 3), date(2026, 8, 10)]
    assert result.weekly[0].summary.n == 6 and not result.weekly[0].summary.suppressed
    assert result.weekly[1].summary.n == 1 and result.weekly[1].summary.suppressed
    assert result.summary.n == 7 and result.summary.median == 4.0
    assert result.unit == "seconds"


def test_participation_reports_the_share_with_at_least_one_reviewer() -> None:
    values = [0, 1, 2, 0, 3, 1, 1, 0]
    samples = [Sample(f"#{i}", at(4), float(v)) for i, v in enumerate(values)]
    result = summarize_metric("review_participation", MetricSamples(samples), WINDOW)
    assert result.share is not None
    assert (result.share.n, result.share.value, result.share.suppressed) == (8, 5 / 8, False)


def test_a_share_of_nothing_is_suppressed_not_a_division_by_zero() -> None:
    result = summarize_metric("review_participation", MetricSamples([]), WINDOW)
    assert result.share is not None
    assert (result.share.n, result.share.value, result.share.suppressed) == (0, None, True)


def test_turnaround_is_also_summarised_per_reviewer_busiest_first() -> None:
    samples = [Sample(f"#{i} @bob", at(4), 60.0, group="bob") for i in range(6)] + [
        Sample("#9 @carol", at(4), 30.0, group="carol")
    ]
    result = summarize_metric("review_turnaround", MetricSamples(samples), WINDOW)
    assert result.by_reviewer is not None
    assert [(g.name, g.summary.n, g.summary.suppressed) for g in result.by_reviewer] == [
        ("bob", 6, False),
        ("carol", 1, True),
    ]


async def test_a_repository_never_synced_reports_seven_suppressed_metrics(
    db_session: AsyncSession,
) -> None:
    repo = await Builder(db_session).repo()
    results = await compute_all(db_session, repo.id, WINDOW, frozenset())

    assert [r.key for r in results] == list(METRIC_KEYS)
    for result in results:
        assert result.summary.n == 0 and result.summary.suppressed, result.key
        assert all(w.summary.suppressed for w in result.weekly), result.key
    participation = next(r for r in results if r.key == "review_participation")
    assert participation.share is not None and participation.share.value is None


async def test_compute_all_puts_samples_in_their_closing_week(db_session: AsyncSession) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    alice = await b.actor("alice")
    for n in range(1, 6):
        await b.pr(
            repo,
            n,
            author=alice,
            created=at(4) - timedelta(hours=n),
            merged=at(11),
        )

    results = await compute_all(db_session, repo.id, WINDOW, frozenset())
    cycle = next(r for r in results if r.key == "cycle_time")
    assert [w.summary.n for w in cycle.weekly] == [0, 5]
