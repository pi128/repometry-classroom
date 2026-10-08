"""Median and p75 with a sample size, or nothing.

Percentiles use linear interpolation between closest ranks -- the definition of
Postgres `percentile_cont`, which a test checks this against. Fewer than
MIN_SAMPLES items gives no number at all: a median of three pull requests is an
anecdote, and a tile showing it would look exactly like a fact.
"""

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

MIN_SAMPLES = 5


@dataclass(frozen=True)
class Summary:
    n: int
    median: float | None
    p75: float | None
    suppressed: bool


def percentile(sorted_values: Sequence[float], p: float) -> float:
    if not sorted_values:
        raise ValueError("percentile of no values")
    if not 0.0 <= p <= 1.0:
        raise ValueError(f"percentile {p} is outside [0, 1]")
    position = p * (len(sorted_values) - 1)
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return float(sorted_values[lower])
    weight = position - lower
    return float(sorted_values[lower] + (sorted_values[upper] - sorted_values[lower]) * weight)


def summarize(values: Iterable[float]) -> Summary:
    ordered = sorted(float(v) for v in values)
    n = len(ordered)
    if n < MIN_SAMPLES:
        return Summary(n=n, median=None, p75=None, suppressed=True)
    return Summary(
        n=n, median=percentile(ordered, 0.5), p75=percentile(ordered, 0.75), suppressed=False
    )
