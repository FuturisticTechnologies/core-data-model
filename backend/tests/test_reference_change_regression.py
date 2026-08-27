"""Before and after check for pay run totals on a reference data change (SNOV-461).

Checks the sample of closed runs, the comparison with the stored totals, the reference
row named for each difference, the defects that no reference row explains, and the
worked example.
"""
from __future__ import annotations

import csv
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from app.core.reference_change_log import Change, ReferenceRow, changes_for, load_rows
from app.core.reference_change_regression import (
    MEASURES,
    ClosedRun,
    RegressionError,
    sample_runs,
    totals,
)
from app.core.statutory_reference import SEED_ROWS

D = Decimal
HANDBOOK = Path(__file__).resolve().parents[2] / "docs" / "handbook"


def stored(**over: str) -> dict[str, str]:
    base = {
        "gross": "25000.00", "tax": "1200.00", "employee_ni": "800.00",
        "employer_ni": "415.00", "statutory": "0.00",
    }
    return {**base, **over}


def run(run_id: str, day: date, **over: str) -> ClosedRun:
    return ClosedRun(run_id, day, stored(**over))


def test_a_closed_run_keeps_all_five_totals_as_money() -> None:
    closed = run(" R1 ", date(2026, 4, 30), tax="1200.005")
    assert closed.run_id == "R1"
    assert tuple(closed.stored) == MEASURES
    assert closed.stored["tax"] == D("1200.01")


def test_a_missing_total_or_a_float_is_refused_not_read_as_zero() -> None:
    incomplete = {k: v for k, v in stored().items() if k != "statutory"}
    with pytest.raises(RegressionError, match="no statutory total"):
        ClosedRun("R1", date(2026, 4, 30), incomplete)
    with pytest.raises(RegressionError, match="float"):
        ClosedRun("R1", date(2026, 4, 30), {**stored(), "gross": 25000.5})
    with pytest.raises(RegressionError, match="run_id"):
        ClosedRun(" ", date(2026, 4, 30), stored())
    assert totals(stored(), "x")["gross"] == D("25000.00")


def runs(count: int) -> list[ClosedRun]:
    return [run(f"R{i:02d}", date(2026, 1, 1 + i)) for i in range(count)]


def test_a_sample_larger_than_the_runs_gives_every_run_in_date_order() -> None:
    mixed = [run("B", date(2026, 5, 1)), run("A", date(2026, 4, 1))]
    assert [r.run_id for r in sample_runs(mixed, 10)] == ["A", "B"]


def test_a_sample_is_spread_across_the_period_and_keeps_the_first_and_last() -> None:
    picked = [r.run_id for r in sample_runs(runs(11), 3)]
    assert picked == ["R00", "R05", "R10"]


def test_the_same_runs_are_picked_every_time_whatever_order_they_come_in() -> None:
    forward = runs(20)
    assert sample_runs(forward, 5) == sample_runs(list(reversed(forward)), 5)
    assert len({r.run_id for r in sample_runs(forward, 5)}) == 5


def test_a_sample_of_one_is_the_first_run() -> None:
    assert [r.run_id for r in sample_runs(runs(4), 1)] == ["R00"]


def test_a_run_listed_twice_or_an_empty_sample_is_refused() -> None:
    with pytest.raises(RegressionError, match="more than once"):
        sample_runs([*runs(3), runs(3)[0]], 2)
    with pytest.raises(RegressionError, match="at least one"):
        sample_runs(runs(3), 0)
