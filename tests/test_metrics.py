"""Hand-worked examples for the reliability formulas."""

from datetime import datetime

from app import metrics
from app.metrics import Interval

DAY = datetime(2026, 1, 1)
END = datetime(2026, 1, 2)  # a 24-hour period


def test_breakdown_fully_inside_period_counts_its_full_length() -> None:
    iv = Interval(datetime(2026, 1, 1, 6), datetime(2026, 1, 1, 9))
    assert metrics.overlap_hours(iv, DAY, END) == 3


def test_breakdown_that_started_before_the_period_is_clipped() -> None:
    iv = Interval(datetime(2025, 12, 31, 20), datetime(2026, 1, 1, 2))
    assert metrics.overlap_hours(iv, DAY, END) == 2


def test_open_breakdown_runs_to_end_of_period() -> None:
    iv = Interval(datetime(2026, 1, 1, 18), None)
    assert metrics.overlap_hours(iv, DAY, END) == 6


def test_availability_from_downtime() -> None:
    # 24h period, 6h down -> 75%
    assert metrics.availability_pct(24, 6) == 75.0


def test_mtbf_and_mttr() -> None:
    # 120 operating hours and 3 failures -> MTBF 40h
    assert metrics.mtbf(120, 3) == 40
    assert metrics.mtbf(120, 0) is None  # no failures: undefined, not infinite
    closed = [
        Interval(datetime(2026, 1, 1, 0), datetime(2026, 1, 1, 2)),
        Interval(datetime(2026, 1, 1, 5), datetime(2026, 1, 1, 9)),
    ]
    assert metrics.mttr(closed) == 3  # (2 + 4) / 2


def test_operating_hours_needs_two_readings() -> None:
    assert metrics.operating_hours([1000]) is None
    assert metrics.operating_hours([1000, 1012.5, 1020]) == 20


def test_service_states() -> None:
    assert metrics.service_state(1100, 1000, 250) == (150, "ok")
    assert metrics.service_state(1230, 1000, 250) == (20, "due_soon")  # inside last 10%
    assert metrics.service_state(1260, 1000, 250) == (-10, "overdue")
