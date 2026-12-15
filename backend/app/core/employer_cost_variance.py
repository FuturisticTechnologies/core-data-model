"""Employer NI and pension cost variance by month (SNOV-509).

For each employer and each NI category, the employer NI and employer pension cost of a
month is compared with the previous month and with the same month last year. A movement
at or above an agreed threshold is flagged and given the causes the figures show:
headcount, starters, leavers or a rate change. Nothing is invented: a flagged movement
with no cause the data shows is called unexplained.

Pure functions over plain values, so the rules can be checked without a database. Money
handling is shared with ``app.core.pay_run_ni_totals``.
"""
from __future__ import annotations

import calendar
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from app.core.ni_reference import CATEGORIES
from app.core.pay_run_ni_totals import ZERO, PayRunTotalsError, money
from app.core.report_export import csv_bytes, fixed

#: The two costs that are compared, in the order they are reported.
MEASURES: tuple[str, ...] = ("employer_ni", "employer_pension")

#: What each month is compared with, in the order they are reported.
COMPARISONS: tuple[str, ...] = ("previous_month", "same_month_last_year")

#: The category name used for an employer's total across every NI category.
ALL = "ALL"


class CostVarianceError(ValueError):
    """Bad input to the cost variance report."""


def _text(name: str, value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise CostVarianceError(f"{name} must be a non-empty string")
    return value.strip()


def month_start(value: date) -> date:
    """The first day of the month that ``value`` falls in."""
    if not isinstance(value, date):
        raise CostVarianceError(f"a month must be a date: {value!r}")
    return value.replace(day=1)


def month_end(value: date) -> date:
    first = month_start(value)
    return first.replace(day=calendar.monthrange(first.year, first.month)[1])


def previous_month(value: date) -> date:
    return month_start(month_start(value) - timedelta(days=1))


def same_month_last_year(value: date) -> date:
    first = month_start(value)
    return first.replace(year=first.year - 1)


def _count(name: str, value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise CostVarianceError(f"{name} must be a whole number, not negative: {value!r}")
    return value


@dataclass(frozen=True)
class CostLine:
    """One employer's cost for one NI category in one month, with the people behind it."""

    employer_id: str
    month: date
    ni_category: str
    headcount: int
    starters: int
    leavers: int
    employer_ni: Decimal
    employer_pension: Decimal

    def __post_init__(self) -> None:
        object.__setattr__(self, "employer_id", _text("employer_id", self.employer_id))
        object.__setattr__(self, "month", month_start(self.month))
        category = _text("ni_category", self.ni_category).upper()
        if category not in CATEGORIES:
            raise CostVarianceError(f"{category!r} is not an NI category")
        object.__setattr__(self, "ni_category", category)
        for name in ("headcount", "starters", "leavers"):
            _count(name, getattr(self, name))
        for name in MEASURES:
            try:
                amount = money(getattr(self, name))
            except PayRunTotalsError as exc:
                raise CostVarianceError(f"{self.employer_id} {self.month}: {name}: {exc}") from exc
            if amount < ZERO:
                raise CostVarianceError(
                    f"{self.employer_id} {self.month}: {name} must not be negative: {amount}"
                )
            object.__setattr__(self, name, amount)


@dataclass(frozen=True)
class Totals:
    """Cost and people for one employer and category (or all categories) in one month."""

    headcount: int
    starters: int
    leavers: int
    employer_ni: Decimal
    employer_pension: Decimal

    def amount(self, measure: str) -> Decimal:
        return getattr(self, measure)


def totals_for(
    lines: Iterable[CostLine], employer_id: str, category: str, month: date
) -> Totals | None:
    """The totals for a month, or ``None`` if there is no line for it (not zero).

    ``category`` is an NI category or ``ALL`` for the employer's total.
    """
    found = [
        line for line in lines
        if line.employer_id == employer_id and line.month == month_start(month)
        and category in (ALL, line.ni_category)
    ]
    if not found:
        return None
    return Totals(
        headcount=sum(line.headcount for line in found),
        starters=sum(line.starters for line in found),
        leavers=sum(line.leavers for line in found),
        employer_ni=money(sum((line.employer_ni for line in found), ZERO)),
        employer_pension=money(sum((line.employer_pension for line in found), ZERO)),
    )
