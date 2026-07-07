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
