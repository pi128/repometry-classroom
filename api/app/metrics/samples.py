"""What a metric query returns: the items it counted, not a statistic.

Returning samples rather than a percentile means a test can pin *which* pull
requests were counted -- where edge-case bugs actually hide -- and the weekly
trend is the same summary applied to samples grouped by week. See ADR 0011.
"""

from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True)
class Sample:
    key: str  # what was counted, e.g. "#123" or "#123 @alice"
    at: datetime  # the closing event; decides the window and the week
    value: float  # seconds, lines, commits, or reviewers
    group: str | None = None  # reviewer login, for per-reviewer turnaround


@dataclass
class MetricSamples:
    samples: list[Sample]
    counts: dict[str, int] = field(default_factory=dict)
