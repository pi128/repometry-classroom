"""All seven metrics for one repository and window.

Every figure -- the summary, each week, each reviewer -- goes through the same
`summarize`, so there is one percentile implementation and one suppression
rule rather than fourteen.
"""

from collections import defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession

from app.metrics.queries_other import commit_frequency, issue_lead_time
from app.metrics.queries_pr import cycle_time, pr_size, review_participation, time_to_first_review
from app.metrics.samples import MetricSamples, Sample
from app.metrics.stats import MIN_SAMPLES, Summary, summarize
from app.metrics.turnaround import review_turnaround
from app.metrics.window import Window, week_start, weeks_in

Query = Callable[[AsyncSession, int, Window, frozenset[str]], Awaitable[MetricSamples]]

QUERIES: dict[str, Query] = {
    "cycle_time": cycle_time,
    "time_to_first_review": time_to_first_review,
    "review_turnaround": review_turnaround,
    "pr_size": pr_size,
    "commit_frequency": commit_frequency,
    "issue_lead_time": issue_lead_time,
    "review_participation": review_participation,
}
METRIC_KEYS = tuple(QUERIES)

UNITS = {
    "cycle_time": "seconds",
    "time_to_first_review": "seconds",
    "review_turnaround": "seconds",
    "pr_size": "lines",
    "commit_frequency": "commits",
    "issue_lead_time": "seconds",
    "review_participation": "reviewers",
}


@dataclass(frozen=True)
class WeekSummary:
    week: date
    summary: Summary


@dataclass(frozen=True)
class GroupSummary:
    name: str
    summary: Summary


@dataclass(frozen=True)
class Share:
    n: int
    value: float | None
    suppressed: bool


@dataclass(frozen=True)
class MetricResult:
    key: str
    unit: str
    summary: Summary
    weekly: list[WeekSummary]
    counts: dict[str, int]
    samples: list[Sample]
    by_reviewer: list[GroupSummary] | None
    share: Share | None


def _weekly(samples: list[Sample], window: Window) -> list[WeekSummary]:
    buckets: dict[date, list[float]] = defaultdict(list)
    for sample in samples:
        buckets[week_start(sample.at)].append(sample.value)
    return [WeekSummary(week, summarize(buckets.get(week, []))) for week in weeks_in(window)]


def _by_reviewer(samples: list[Sample]) -> list[GroupSummary]:
    groups: dict[str, list[float]] = defaultdict(list)
    for sample in samples:
        if sample.group is not None:
            groups[sample.group].append(sample.value)
    summaries = [GroupSummary(name, summarize(values)) for name, values in groups.items()]
    return sorted(summaries, key=lambda g: (-g.summary.n, g.name))


def _share(samples: list[Sample]) -> Share:
    n = len(samples)
    if n < MIN_SAMPLES:
        return Share(n=n, value=None, suppressed=True)
    reviewed = sum(1 for s in samples if s.value >= 1)
    return Share(n=n, value=reviewed / n, suppressed=False)


def summarize_metric(key: str, data: MetricSamples, window: Window) -> MetricResult:
    return MetricResult(
        key=key,
        unit=UNITS[key],
        summary=summarize(s.value for s in data.samples),
        weekly=_weekly(data.samples, window),
        counts=dict(data.counts),
        samples=list(data.samples),
        by_reviewer=_by_reviewer(data.samples) if key == "review_turnaround" else None,
        share=_share(data.samples) if key == "review_participation" else None,
    )


async def compute_all(
    session: AsyncSession, repo_id: int, window: Window, logins: frozenset[str]
) -> list[MetricResult]:
    # Sequential on purpose: one AsyncSession cannot run queries concurrently.
    results = []
    for key, query in QUERIES.items():
        results.append(summarize_metric(key, await query(session, repo_id, window, logins), window))
    return results
