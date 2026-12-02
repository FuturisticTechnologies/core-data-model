"""Pay run NI totals and employer payroll cost (SNOV-384).

A pay run stores three NI-related totals alongside its gross, deductions and net:

* ``employee_ni_total`` - the sum of employee Class 1 NI across the run's lines;
* ``employer_ni_total`` - the sum of employer Class 1 NI across the lines;
* ``employer_payroll_cost`` - gross earnings plus employer NI, per the ticket.

These are stored, so a report can show them without re-summing every line. The
stored figures must tie exactly to the line sums, to the penny. This module holds
the arithmetic and the tie-out rule as pure functions over plain values, so the
rule can be tested without a database. The payroll-engine repository stores the
totals and calls these functions on every pay run and in the data quality sweep.

Every amount is a ``Decimal`` rounded to two places with ROUND_HALF_UP. A float
is refused, because the penny tie-out fails silently on binary floating point.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

PENNY = Decimal("0.01")
ZERO = Decimal("0.00")

#: The check code reported by the data quality sweep when a stored total does not
#: tie to the line sums. The code is stable: it appears in the data quality report.
CHECK_CODE = "PR-NI-01"


class PayRunTotalsError(ValueError):
    """A line or stored total is not a valid money amount."""


@dataclass(frozen=True)
class RunTotals:
    """The three NI-related totals, plus the gross they are built on."""

    gross_earnings: Decimal
    employee_ni_total: Decimal
    employer_ni_total: Decimal
    employer_payroll_cost: Decimal


@dataclass(frozen=True)
class TotalMismatch:
    """One stored total that does not equal the value recomputed from the lines."""

    field: str
    stored: Decimal
    recomputed: Decimal

    @property
    def difference(self) -> Decimal:
        return self.stored - self.recomputed

    def __str__(self) -> str:
        return (
            f"{CHECK_CODE} {self.field}: stored {self.stored} "
            f"vs lines {self.recomputed} (difference {self.difference})"
        )


def money(value: Any) -> Decimal:
    """Coerce to a two-place Decimal. Refuses floats and anything non-numeric."""
    if isinstance(value, float):
        raise PayRunTotalsError("money must not be constructed from a float")
    if value is None or value == "":
        return ZERO.quantize(PENNY)
    try:
        amount = value if isinstance(value, Decimal) else Decimal(str(value))
    except Exception as exc:
        raise PayRunTotalsError(f"not a money amount: {value!r}") from exc
    if not amount.is_finite():
        raise PayRunTotalsError(f"not a finite money amount: {value!r}")
    return amount.quantize(PENNY, rounding=ROUND_HALF_UP)


def employer_payroll_cost(gross_earnings: Decimal, employer_ni: Decimal) -> Decimal:
    """Employer cost = gross earnings + employer NI, to the penny."""
    return money(gross_earnings) + money(employer_ni)


def totals_from_lines(lines: Iterable[Mapping[str, Any]]) -> RunTotals:
    """Sum the employee lines into the run totals.

    Each line must carry ``gross_pay``, ``employee_ni`` and ``employer_ni``. A line
    with no NI field is an error, not zero: a missing figure would otherwise pass
    the tie-out silently.
    """
    gross = ZERO
    employee_ni = ZERO
    employer_ni = ZERO
    for index, line in enumerate(lines):
        for field in ("gross_pay", "employee_ni", "employer_ni"):
            if field not in line:
                raise PayRunTotalsError(f"line {index} has no {field}")
        gross += money(line["gross_pay"])
        employee_ni += money(line["employee_ni"])
        employer_ni += money(line["employer_ni"])
    gross = money(gross)
    employee_ni = money(employee_ni)
    employer_ni = money(employer_ni)
    return RunTotals(
        gross_earnings=gross,
        employee_ni_total=employee_ni,
        employer_ni_total=employer_ni,
        employer_payroll_cost=employer_payroll_cost(gross, employer_ni),
    )


def check_stored_totals(
    stored: Mapping[str, Any],
    lines: Iterable[Mapping[str, Any]],
) -> list[TotalMismatch]:
    """Compare the stored totals with the totals recomputed from the lines.

    Returns every mismatch. An empty list means the stored totals tie exactly to
    the line sums. The stored run must carry ``gross_earnings``,
    ``employee_ni_total``, ``employer_ni_total`` and ``employer_payroll_cost``.
    """
    required = ("gross_earnings", "employee_ni_total", "employer_ni_total", "employer_payroll_cost")
    for field in required:
        if field not in stored:
            raise PayRunTotalsError(f"stored run has no {field}")
    recomputed = totals_from_lines(lines)
    pairs = {
        "gross_earnings": recomputed.gross_earnings,
        "employee_ni_total": recomputed.employee_ni_total,
        "employer_ni_total": recomputed.employer_ni_total,
        "employer_payroll_cost": recomputed.employer_payroll_cost,
    }
    mismatches = []
    for field, expected in pairs.items():
        actual = money(stored[field])
        if actual != expected:
            mismatches.append(TotalMismatch(field=field, stored=actual, recomputed=expected))
    return mismatches


def tie_out(stored: Mapping[str, Any], lines: Iterable[Mapping[str, Any]]) -> None:
    """Raise if any stored total fails to tie out. The export and report call this."""
    mismatches = check_stored_totals(stored, lines)
    if mismatches:
        raise PayRunTotalsError("; ".join(str(m) for m in mismatches))
