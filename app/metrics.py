"""Reliability metrics, written as pure functions over plain data so they can be tested
against hand-worked answers without a database.

Definitions (the ones maintenance planners use):
- availability = (period hours - downtime hours) / period hours
- MTBF (mean time between failures) = operating hours / number of failures
- MTTR (mean time to repair) = total repair hours of closed breakdowns / number closed
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class Interval:
    start: datetime
    end: datetime | None  # None = still open


def hours(seconds: float) -> float:
    return seconds / 3600


def overlap_hours(iv: Interval, period_start: datetime, period_end: datetime) -> float:
    """Hours of the interval that fall inside the period. An open breakdown counts as
    running until the end of the period."""
    end = iv.end or period_end
    start = max(iv.start, period_start)
    stop = min(end, period_end)
    return max(0.0, hours((stop - start).total_seconds()))


def downtime_hours(
    breakdowns: Sequence[Interval], period_start: datetime, period_end: datetime
) -> float:
    return sum(overlap_hours(b, period_start, period_end) for b in breakdowns)


def availability_pct(period_hours: float, downtime: float) -> float:
    if period_hours <= 0:
        return 0.0
    return round(100 * max(0.0, period_hours - downtime) / period_hours, 2)


def operating_hours(readings: Sequence[float]) -> float | None:
    """Hour-meter delta across the period. Needs at least two readings."""
    if len(readings) < 2:
        return None
    return round(max(readings) - min(readings), 1)


def mtbf(operating: float | None, failures: int) -> float | None:
    if operating is None or failures == 0:
        return None
    return round(operating / failures, 2)


def mttr(closed: Sequence[Interval]) -> float | None:
    durations = [hours((b.end - b.start).total_seconds()) for b in closed if b.end is not None]
    if not durations:
        return None
    return round(sum(durations) / len(durations), 2)


def service_state(hour_meter: float, last_service: float, interval: int) -> tuple[float, str]:
    """Return (hours remaining until next service, state). 'due_soon' = inside the last 10%
    of the interval, which is when planners book the machine into the workshop."""
    remaining = round(last_service + interval - hour_meter, 1)
    if remaining < 0:
        return remaining, "overdue"
    if remaining <= interval * 0.1:
        return remaining, "due_soon"
    return remaining, "ok"
