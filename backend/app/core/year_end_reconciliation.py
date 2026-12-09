"""Year-end tax and NI reconciliation against pay run totals (SNOV-459).

For each tax year this sums the employee-level tax and National Insurance, reconciles
the sums to the stored totals of the pay runs for the same period, and lists every
difference by pay run and by employee with its likely cause.

Pure functions over plain values, so the rules can be checked without a database.
Money handling is shared with ``app.core.pay_run_ni_totals`` (floats are refused).
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from app.core.pay_run_ni_totals import PENNY, ZERO, money
from app.core.report_export import csv_bytes
from app.core.statutory_reference import tax_year_for

CHECK_RUN = "YE-RUN-01"
CHECK_EMPLOYEE = "YE-EMP-01"

#: Each line can be a penny out from rounding, so a run or employee can be that many out.
ROUNDING_PER_LINE = PENNY


class ReconciliationError(ValueError):
    """Bad input to the year-end reconciliation."""


class Measure(StrEnum):
    TAX = "tax"
    EMPLOYEE_NI = "employee_ni"
    EMPLOYER_NI = "employer_ni"


MEASURES: tuple[Measure, ...] = tuple(Measure)


class Cause(StrEnum):
    """Likely reason for a difference, reported only where the data shows it."""

    ROUNDING = "rounding"
    NO_LINES_FOR_RUN = "no_employee_lines_for_the_run"
    LINE_NOT_IN_RUN_TOTAL = "an_employee_line_is_not_in_the_run_total"
    RUN_TOTAL_UNMATCHED = "the_run_total_has_no_matching_employee_line"
    NO_LINES_FOR_EMPLOYEE = "no_lines_for_the_employee_in_the_tax_year"
    LINE_IN_OTHER_TAX_YEAR = "an_employee_line_is_in_another_tax_year"
    UNEXPLAINED = "unexplained"


def _text(name: str, value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ReconciliationError(f"{name} must be a non-empty string")
    return value.strip()


def _amounts(owner: str, record: Any) -> dict[Measure, Decimal]:
    """The three money amounts of a record, refusing floats and negatives."""
    amounts: dict[Measure, Decimal] = {}
    for measure in MEASURES:
        try:
            amounts[measure] = money(getattr(record, measure.value))
        except ValueError as exc:
            raise ReconciliationError(f"{owner} {measure.value}: {exc}") from exc
    return amounts


@dataclass(frozen=True)
class PayRunTotals:
    """The tax and NI stored on a pay run."""

    run_id: str
    pay_date: date
    tax: Decimal
    employee_ni: Decimal
    employer_ni: Decimal

    def __post_init__(self) -> None:
        object.__setattr__(self, "run_id", _text("run_id", self.run_id))
        for measure, value in _amounts(f"run {self.run_id}", self).items():
            object.__setattr__(self, measure.value, value)

    @property
    def tax_year(self) -> str:
        return tax_year_for(self.pay_date)


@dataclass(frozen=True)
class EmployeeRunLine:
    """An employee's tax and NI in one pay run."""

    run_id: str
    employee_id: str
    tax: Decimal
    employee_ni: Decimal
    employer_ni: Decimal

    def __post_init__(self) -> None:
        object.__setattr__(self, "run_id", _text("run_id", self.run_id))
        object.__setattr__(self, "employee_id", _text("employee_id", self.employee_id))
        owner = f"run {self.run_id} employee {self.employee_id}"
        for measure, value in _amounts(owner, self).items():
            object.__setattr__(self, measure.value, value)


@dataclass(frozen=True)
class EmployeeYearEnd:
    """An employee's year-end figures for a tax year, as recorded for year-end reporting."""

    tax_year: str
    employee_id: str
    tax: Decimal
    employee_ni: Decimal
    employer_ni: Decimal

    def __post_init__(self) -> None:
        object.__setattr__(self, "tax_year", _text("tax_year", self.tax_year))
        object.__setattr__(self, "employee_id", _text("employee_id", self.employee_id))
        owner = f"{self.tax_year} employee {self.employee_id}"
        for measure, value in _amounts(owner, self).items():
            object.__setattr__(self, measure.value, value)


def validate_inputs(runs: Iterable[PayRunTotals], lines: Iterable[EmployeeRunLine]) -> None:
    """Refuse duplicates and lines for runs that are not given: a stray line is a defect."""
    run_ids = [r.run_id for r in runs]
    if len(set(run_ids)) != len(run_ids):
        raise ReconciliationError("a pay run is listed more than once")
    keys = [(line.run_id, line.employee_id) for line in lines]
    if len(set(keys)) != len(keys):
        raise ReconciliationError("an employee has more than one line in a pay run")
    stray = sorted({line.run_id for line in lines} - set(run_ids))
    if stray:
        raise ReconciliationError(f"lines for pay runs that are not given: {', '.join(stray)}")


@dataclass(frozen=True)
class Difference:
    """A control value and the employee lines that should add up to it, and the gap."""

    level: str
    check: str
    tax_year: str
    run_id: str
    employee_id: str
    measure: Measure
    control: Decimal
    lines: Decimal
    cause: Cause

    @property
    def difference(self) -> Decimal:
        """Control less lines: positive when the lines add up to too little."""
        return self.control - self.lines


def _is_rounding(difference: Decimal, line_count: int) -> bool:
    return abs(difference) <= ROUNDING_PER_LINE * max(line_count, 1)


def run_differences(
    runs: Iterable[PayRunTotals], lines: Iterable[EmployeeRunLine]
) -> list[Difference]:
    """Each pay run's stored total against the sum of its employee lines, per measure.

    A difference is given the first cause that fits: within a penny a line (rounding), no
    lines at all for the run, the lines exceeding the total by exactly one line (that
    line is not in the total), or the total exceeding the lines with nothing to match.
    """
    runs, lines = list(runs), list(lines)
    validate_inputs(runs, lines)
    by_run: dict[str, list[EmployeeRunLine]] = defaultdict(list)
    for line in lines:
        by_run[line.run_id].append(line)
    found: list[Difference] = []
    for run in sorted(runs, key=lambda r: (r.pay_date, r.run_id)):
        mine = by_run.get(run.run_id, [])
        stored = _amounts(f"run {run.run_id}", run)
        for measure in MEASURES:
            summed = sum((getattr(x, measure.value) for x in mine), ZERO)
            gap = stored[measure] - summed
            if gap == ZERO:
                continue
            if not mine:
                cause = Cause.NO_LINES_FOR_RUN
            elif _is_rounding(gap, len(mine)):
                cause = Cause.ROUNDING
            elif gap < ZERO and any(getattr(x, measure.value) == -gap for x in mine):
                cause = Cause.LINE_NOT_IN_RUN_TOTAL
            elif gap > ZERO:
                cause = Cause.RUN_TOTAL_UNMATCHED
            else:
                cause = Cause.UNEXPLAINED
            found.append(
                Difference("run", CHECK_RUN, run.tax_year, run.run_id, "", measure,
                           stored[measure], summed, cause)
            )
    return found


def employee_differences(
    runs: Iterable[PayRunTotals],
    lines: Iterable[EmployeeRunLine],
    year_end: Iterable[EmployeeYearEnd],
) -> list[Difference]:
    """Each employee's year-end figure against the sum of their lines in that tax year.

    The tax year of a line is the tax year of its pay run's pay date. Employees with
    lines but no year-end record are compared with zero, so they are not missed.
    """
    runs, lines, year_end = list(runs), list(lines), list(year_end)
    validate_inputs(runs, lines)
    year_of = {r.run_id: r.tax_year for r in runs}
    recorded: dict[tuple[str, str], EmployeeYearEnd] = {}
    for item in year_end:
        key = (item.tax_year, item.employee_id)
        if key in recorded:
            raise ReconciliationError(f"{item.tax_year} lists employee {item.employee_id} twice")
        recorded[key] = item
    summed: dict[tuple[str, str], list[EmployeeRunLine]] = defaultdict(list)
    for line in lines:
        summed[(year_of[line.run_id], line.employee_id)].append(line)
    found: list[Difference] = []
    for tax_year, employee in sorted(recorded.keys() | summed.keys()):
        mine = summed.get((tax_year, employee), [])
        target = recorded.get((tax_year, employee))
        control = (
            _amounts(f"{tax_year} employee {employee}", target)
            if target
            else dict.fromkeys(MEASURES, ZERO)
        )
        others = [
            line for line in lines
            if line.employee_id == employee and year_of[line.run_id] != tax_year
        ]
        for measure in MEASURES:
            total = sum((getattr(x, measure.value) for x in mine), ZERO)
            gap = control[measure] - total
            if gap == ZERO:
                continue
            in_other_year = any(getattr(x, measure.value) in (gap, -gap) for x in others)
            if not mine:
                cause = (
                    Cause.LINE_IN_OTHER_TAX_YEAR if in_other_year else Cause.NO_LINES_FOR_EMPLOYEE
                )
            elif _is_rounding(gap, len(mine)):
                cause = Cause.ROUNDING
            elif in_other_year:
                cause = Cause.LINE_IN_OTHER_TAX_YEAR
            else:
                cause = Cause.UNEXPLAINED
            found.append(
                Difference("employee", CHECK_EMPLOYEE, tax_year, "", employee, measure,
                           control[measure], total, cause)
            )
    return found


@dataclass(frozen=True)
class MeasureTotals:
    """A tax year's totals for one measure, from each of the three sources."""

    measure: Measure
    employee_lines: Decimal
    pay_runs: Decimal
    year_end: Decimal | None

    @property
    def run_difference(self) -> Decimal:
        return self.pay_runs - self.employee_lines

    @property
    def year_end_difference(self) -> Decimal | None:
        return None if self.year_end is None else self.year_end - self.employee_lines


@dataclass(frozen=True)
class YearEndReport:
    tax_year: str
    totals: tuple[MeasureTotals, ...]
    differences: tuple[Difference, ...]

    @property
    def is_reconciled(self) -> bool:
        return not self.differences


def reconcile_year_end(
    runs: Iterable[PayRunTotals],
    lines: Iterable[EmployeeRunLine],
    year_end: Iterable[EmployeeYearEnd] | None = None,
) -> list[YearEndReport]:
    """One report per tax year, oldest first: totals from each source and every difference.

    Without year-end figures only the pay run totals are reconciled, and the year-end
    totals are empty rather than zero. With them the employee-level check is made too.
    """
    runs, lines = list(runs), list(lines)
    validate_inputs(runs, lines)
    recorded = None if year_end is None else list(year_end)
    year_of = {r.run_id: r.tax_year for r in runs}
    years = sorted({r.tax_year for r in runs} | {y.tax_year for y in recorded or []})
    differences = run_differences(runs, lines)
    if recorded is not None:
        differences += employee_differences(runs, lines, recorded)
    reports = []
    for year in years:
        totals = []
        for measure in MEASURES:
            name = measure.value
            totals.append(
                MeasureTotals(
                    measure,
                    sum((getattr(x, name) for x in lines if year_of[x.run_id] == year), ZERO),
                    sum((getattr(r, name) for r in runs if r.tax_year == year), ZERO),
                    None if recorded is None
                    else sum((getattr(y, name) for y in recorded if y.tax_year == year), ZERO),
                )
            )
        mine = tuple(d for d in differences if d.tax_year == year)
        reports.append(YearEndReport(year, tuple(totals), mine))
    return reports


DIFFERENCE_COLUMNS: tuple[str, ...] = (
    "tax_year", "level", "check", "pay_run_id", "employee_id", "measure",
    "control_value", "employee_lines", "difference", "cause",
)
TOTAL_COLUMNS: tuple[str, ...] = (
    "tax_year", "measure", "employee_lines", "pay_runs", "pay_run_difference",
    "year_end", "year_end_difference",
)


def _fixed(value: Decimal | None) -> str:
    return "" if value is None else f"{value:.2f}"


def difference_rows(reports: Iterable[YearEndReport]) -> list[dict[str, str]]:
    """Every difference, by tax year, then pay runs, then employees."""
    rows = []
    for report in reports:
        ordered = sorted(
            report.differences,
            key=lambda d: (d.level != "run", d.run_id, d.employee_id, d.measure.value),
        )
        for diff in ordered:
            rows.append(
                {
                    "tax_year": diff.tax_year,
                    "level": diff.level,
                    "check": diff.check,
                    "pay_run_id": diff.run_id,
                    "employee_id": diff.employee_id,
                    "measure": diff.measure.value,
                    "control_value": _fixed(diff.control),
                    "employee_lines": _fixed(diff.lines),
                    "difference": _fixed(diff.difference),
                    "cause": diff.cause.value,
                }
            )
    return rows


def total_rows(reports: Iterable[YearEndReport]) -> list[dict[str, str]]:
    """The totals by tax year and measure, with each difference alongside."""
    return [
        {
            "tax_year": report.tax_year,
            "measure": t.measure.value,
            "employee_lines": _fixed(t.employee_lines),
            "pay_runs": _fixed(t.pay_runs),
            "pay_run_difference": _fixed(t.run_difference),
            "year_end": _fixed(t.year_end),
            "year_end_difference": _fixed(t.year_end_difference),
        }
        for report in reports
        for t in report.totals
    ]


def difference_csv(reports: Iterable[YearEndReport]) -> bytes:
    """Differences in the shared finance CSV (UTF-8 with BOM, every field quoted)."""
    return csv_bytes(DIFFERENCE_COLUMNS, difference_rows(reports))


def total_csv(reports: Iterable[YearEndReport]) -> bytes:
    return csv_bytes(TOTAL_COLUMNS, total_rows(reports))


__all__ = [
    "CHECK_EMPLOYEE",
    "CHECK_RUN",
    "DIFFERENCE_COLUMNS",
    "MEASURES",
    "TOTAL_COLUMNS",
    "Cause",
    "Difference",
    "EmployeeRunLine",
    "EmployeeYearEnd",
    "Measure",
    "MeasureTotals",
    "PayRunTotals",
    "ReconciliationError",
    "YearEndReport",
    "difference_csv",
    "difference_rows",
    "employee_differences",
    "reconcile_year_end",
    "run_differences",
    "total_csv",
    "total_rows",
    "validate_inputs",
]
