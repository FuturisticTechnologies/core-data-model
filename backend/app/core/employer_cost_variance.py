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


#: The default threshold is a percentage. The agreed figure is a parameter of the report.
DEFAULT_THRESHOLD_PERCENT = Decimal("10")

CAUSE_RATE_CHANGE = "rate_change"
CAUSE_HEADCOUNT = "headcount_change"
CAUSE_STARTERS = "starters"
CAUSE_LEAVERS = "leavers"
CAUSE_UNEXPLAINED = "unexplained"

FLAGGED = "flagged"
WITHIN = "within_threshold"
NOT_COMPARABLE = "not_comparable"


def require_threshold(value: Any) -> Decimal:
    """A threshold is a percentage above zero, as a Decimal, never a float."""
    if isinstance(value, float) or not isinstance(value, (Decimal, int, str)):
        raise CostVarianceError("the threshold must be a Decimal percentage, not a float")
    try:
        threshold = Decimal(str(value))
    except Exception as exc:
        raise CostVarianceError(f"the threshold is not a number: {value!r}") from exc
    if not threshold.is_finite() or threshold <= ZERO:
        raise CostVarianceError(f"the threshold must be above zero: {threshold}")
    return threshold


def variance_percent(difference: Decimal, baseline: Decimal) -> Decimal | None:
    """The movement as a percentage of the baseline, or ``None`` when the baseline is nil."""
    if baseline == ZERO:
        return None
    return (difference * 100 / baseline).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def is_flagged(percent: Decimal | None, threshold: Decimal) -> bool:
    """A movement at or above the threshold, up or down, is flagged."""
    return percent is not None and abs(percent) >= threshold


def rate_changed(change_dates: Iterable[date], baseline: date, current: date) -> bool:
    """Whether a rate took effect after the baseline month ended, up to the end of the month."""
    return any(month_end(baseline) < day <= month_end(current) for day in change_dates)


def causes_for(
    current: Totals,
    baseline: Totals,
    difference: Decimal,
    *,
    rate_change: bool,
    use_flows: bool,
) -> tuple[str, ...]:
    """The causes the figures show for a movement, or ``unexplained``.

    Starters and leavers are the month's own flows, so they explain a month-on-month movement
    but not a year-on-year one. Headcount must move the same way as the cost to explain it.
    """
    causes: list[str] = []
    if rate_change:
        causes.append(CAUSE_RATE_CHANGE)
    moved = current.headcount - baseline.headcount
    if (difference > ZERO and moved > 0) or (difference < ZERO and moved < 0):
        causes.append(CAUSE_HEADCOUNT)
    if use_flows and difference > ZERO and current.starters > 0:
        causes.append(CAUSE_STARTERS)
    if use_flows and difference < ZERO and current.leavers > 0:
        causes.append(CAUSE_LEAVERS)
    return tuple(causes) or (CAUSE_UNEXPLAINED,)


@dataclass(frozen=True)
class Movement:
    """One cost compared with one earlier month, with its status and causes."""

    employer_id: str
    ni_category: str
    month: date
    measure: str
    comparison: str
    baseline_month: date
    current: Decimal
    baseline: Decimal | None
    difference: Decimal | None
    percent: Decimal | None
    status: str
    causes: tuple[str, ...]


def compare(
    employer_id: str,
    category: str,
    month: date,
    measure: str,
    comparison: str,
    current: Totals | None,
    baseline: Totals | None,
    threshold: Decimal,
    rate_change_dates: Iterable[date] = (),
) -> Movement:
    """Compare one cost with the previous month or the same month last year.

    No baseline (nothing for that month) or a nil baseline gives ``not_comparable``, never a
    percentage of nothing. A month with no line for the employer and category counts as nil.
    """
    month = month_start(month)
    baseline_month = (
        previous_month(month) if comparison == "previous_month" else same_month_last_year(month)
    )
    now = current if current is not None else Totals(0, 0, 0, ZERO, ZERO)
    amount = now.amount(measure)
    if baseline is None or baseline.amount(measure) == ZERO:
        return Movement(
            employer_id, category, month, measure, comparison, baseline_month, amount,
            None if baseline is None else baseline.amount(measure), None, None,
            NOT_COMPARABLE, (),
        )
    base = baseline.amount(measure)
    difference = amount - base
    percent = variance_percent(difference, base)
    if not is_flagged(percent, threshold):
        return Movement(
            employer_id, category, month, measure, comparison, baseline_month, amount, base,
            difference, percent, WITHIN, (),
        )
    causes = causes_for(
        now, baseline, difference,
        rate_change=rate_changed(rate_change_dates, baseline_month, month),
        use_flows=comparison == "previous_month",
    )
    return Movement(
        employer_id, category, month, measure, comparison, baseline_month, amount, base,
        difference, percent, FLAGGED, causes,
    )


@dataclass(frozen=True)
class VarianceReport:
    month: date
    threshold: Decimal
    movements: tuple[Movement, ...]

    @property
    def flagged(self) -> tuple[Movement, ...]:
        return tuple(m for m in self.movements if m.status == FLAGGED)

    @property
    def unexplained(self) -> tuple[Movement, ...]:
        return tuple(m for m in self.flagged if m.causes == (CAUSE_UNEXPLAINED,))


def build_report(
    lines: Iterable[CostLine],
    month: date,
    threshold: Any = DEFAULT_THRESHOLD_PERCENT,
    rate_changes: Mapping[str, Iterable[date]] | None = None,
) -> VarianceReport:
    """Compare a month with the previous month and the same month last year.

    Results are given for each employer and NI category, and for each employer across every
    category (``ALL``). ``rate_changes`` maps a measure to the dates a rate took effect.
    Two lines for one employer, category and month are refused.
    """
    lines = list(lines)
    keys = [(line.employer_id, line.month, line.ni_category) for line in lines]
    if len(set(keys)) != len(keys):
        raise CostVarianceError("an employer has two lines for one category in a month")
    limit = require_threshold(threshold)
    month = month_start(month)
    changes = {m: sorted(days) for m, days in (rate_changes or {}).items()}
    wanted: dict[str, set[str]] = defaultdict(set)
    for line in lines:
        if line.month in (month, previous_month(month), same_month_last_year(month)):
            wanted[line.employer_id].update((ALL, line.ni_category))
    movements: list[Movement] = []
    for employer in sorted(wanted):
        for category in sorted(wanted[employer], key=lambda c: (c != ALL, c)):
            current = totals_for(lines, employer, category, month)
            for comparison in COMPARISONS:
                base_month = (
                    previous_month(month) if comparison == "previous_month"
                    else same_month_last_year(month)
                )
                baseline = totals_for(lines, employer, category, base_month)
                for measure in MEASURES:
                    movements.append(
                        compare(
                            employer, category, month, measure, comparison, current, baseline,
                            limit, changes.get(measure, ()),
                        )
                    )
    return VarianceReport(month, limit, tuple(movements))


COLUMNS: tuple[str, ...] = (
    "month", "employer_id", "ni_category", "measure", "comparison", "baseline_month",
    "current", "baseline", "difference", "percent", "status", "causes",
)


def report_rows(report: VarianceReport, flagged_only: bool = False) -> list[dict[str, str]]:
    """One row per employer, category, cost and comparison. ``causes`` is joined with ``;``."""
    source = report.flagged if flagged_only else report.movements
    return [
        {
            "month": m.month.strftime("%Y-%m"),
            "employer_id": m.employer_id,
            "ni_category": m.ni_category,
            "measure": m.measure,
            "comparison": m.comparison,
            "baseline_month": m.baseline_month.strftime("%Y-%m"),
            "current": fixed(m.current),
            "baseline": fixed(m.baseline),
            "difference": fixed(m.difference),
            "percent": "" if m.percent is None else f"{m.percent:.2f}",
            "status": m.status,
            "causes": ";".join(m.causes),
        }
        for m in source
    ]


def report_csv(report: VarianceReport, flagged_only: bool = False) -> bytes:
    """The report in the shared finance CSV format (UTF-8 with BOM, every field quoted)."""
    return csv_bytes(COLUMNS, report_rows(report, flagged_only))


__all__ = [
    "ALL",
    "CAUSE_HEADCOUNT",
    "CAUSE_LEAVERS",
    "CAUSE_RATE_CHANGE",
    "CAUSE_STARTERS",
    "CAUSE_UNEXPLAINED",
    "COLUMNS",
    "COMPARISONS",
    "DEFAULT_THRESHOLD_PERCENT",
    "FLAGGED",
    "MEASURES",
    "NOT_COMPARABLE",
    "WITHIN",
    "CostLine",
    "CostVarianceError",
    "Movement",
    "Totals",
    "VarianceReport",
    "build_report",
    "causes_for",
    "compare",
    "is_flagged",
    "month_end",
    "month_start",
    "previous_month",
    "rate_changed",
    "report_csv",
    "report_rows",
    "require_threshold",
    "same_month_last_year",
    "totals_for",
    "variance_percent",
]
