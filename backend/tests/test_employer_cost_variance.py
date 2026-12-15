"""Employer NI and pension cost variance by month (SNOV-509).

Checks the monthly totals, the movement against the previous month and the same month last
year, the threshold, the causes given for a flagged movement and the report by employer and
NI category.
"""
from __future__ import annotations

import csv
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from app.core.employer_cost_variance import (
    ALL,
    CostLine,
    CostVarianceError,
    Totals,
    month_end,
    month_start,
    previous_month,
    same_month_last_year,
    totals_for,
)

D = Decimal
HANDBOOK = Path(__file__).resolve().parents[2] / "docs" / "handbook"


def line(
    employer: str = "EMP-1", month: date = date(2026, 6, 1), category: str = "A",
    headcount: int = 100, starters: int = 0, leavers: int = 0,
    ni: str = "10000.00", pension: str = "4000.00",
) -> CostLine:
    return CostLine(employer, month, category, headcount, starters, leavers, D(ni), D(pension))


def test_a_line_is_for_the_month_it_falls_in_and_keeps_money_to_the_penny() -> None:
    item = line(month=date(2026, 6, 17), category="a", ni="10000.005")
    assert item.month == date(2026, 6, 1)
    assert item.ni_category == "A"
    assert item.employer_ni == D("10000.01")


def test_a_line_must_have_an_employer_a_category_whole_counts_and_money() -> None:
    with pytest.raises(CostVarianceError, match="employer_id"):
        line(employer=" ")
    with pytest.raises(CostVarianceError, match="not an NI category"):
        line(category="Q")
    with pytest.raises(CostVarianceError, match="headcount"):
        line(headcount=-1)
    with pytest.raises(CostVarianceError, match="starters"):
        CostLine("E", date(2026, 6, 1), "A", 1, True, 0, D("1"), D("1"))  # type: ignore[arg-type]
    with pytest.raises(CostVarianceError, match="float"):
        CostLine("E", date(2026, 6, 1), "A", 1, 0, 0, 10.5, D("1"))  # type: ignore[arg-type]
    with pytest.raises(CostVarianceError, match="must not be negative"):
        line(pension="-1.00")


def test_month_helpers_cross_year_ends_and_leap_years() -> None:
    assert previous_month(date(2026, 1, 15)) == date(2025, 12, 1)
    assert same_month_last_year(date(2026, 3, 20)) == date(2025, 3, 1)
    assert month_end(date(2024, 2, 10)) == date(2024, 2, 29)
    assert month_start(date(2026, 6, 30)) == date(2026, 6, 1)


def test_totals_add_the_categories_for_all_and_are_none_when_there_is_no_line() -> None:
    lines = [
        line(category="A", headcount=100, starters=4, ni="1000.00", pension="400.00"),
        line(category="M", headcount=20, leavers=2, ni="150.50", pension="70.25"),
        line(employer="EMP-2", headcount=7, ni="999.00"),
    ]
    both = totals_for(lines, "EMP-1", ALL, date(2026, 6, 20))
    assert both == Totals(120, 4, 2, D("1150.50"), D("470.25"))
    assert totals_for(lines, "EMP-1", "M", date(2026, 6, 1)).headcount == 20
    assert totals_for(lines, "EMP-1", "A", date(2026, 5, 1)) is None
    assert totals_for(lines, "EMP-3", ALL, date(2026, 6, 1)) is None
