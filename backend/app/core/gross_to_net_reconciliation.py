"""Gross-to-net reconciliation by pay frequency (SNOV-508).

For every payslip, gross pay less tax, employee NI, employee pension and other
deductions must equal net pay. This module checks that for each payslip, gives a cause
for any payslip that does not add up, and summarises totals and exceptions for each pay
run and for each pay frequency (weekly, fortnightly, four-weekly and monthly).

Pure functions over plain values, so the rules can be checked without a database. Money
handling is shared with ``app.core.pay_run_ni_totals``.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from app.core.pay_run_ni_totals import ZERO, PayRunTotalsError, money
from app.core.payroll_framework import PAY_FREQUENCY_CODES
from app.core.report_export import csv_bytes, fixed

CHECK_CODE = "GTN-01"

#: Pay frequencies in the order they are reported.
FREQUENCIES: tuple[str, ...] = ("weekly", "fortnightly", "four_weekly", "monthly")

#: The deductions between gross and net, in the order they are taken.
DEDUCTIONS: tuple[str, ...] = ("tax", "employee_ni", "employee_pension", "other_deductions")


class ReconciliationError(ValueError):
    """Bad input to the gross-to-net reconciliation."""


def _text(name: str, value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ReconciliationError(f"{name} must be a non-empty string")
    return value.strip()


@dataclass(frozen=True)
class Payslip:
    """One payslip: gross pay, each deduction and the net pay that was stored."""

    payslip_id: str
    pay_run_id: str
    employee_id: str
    frequency: str
    gross_pay: Decimal
    tax: Decimal
    employee_ni: Decimal
    employee_pension: Decimal
    other_deductions: Decimal
    net_pay: Decimal

    def __post_init__(self) -> None:
        for name in ("payslip_id", "pay_run_id", "employee_id"):
            object.__setattr__(self, name, _text(name, getattr(self, name)))
        frequency = _text("frequency", self.frequency).lower().replace("-", "_")
        if frequency not in PAY_FREQUENCY_CODES:
            raise ReconciliationError(
                f"payslip {self.payslip_id}: {self.frequency!r} is not a pay frequency"
            )
        object.__setattr__(self, "frequency", frequency)
        for name in ("gross_pay", *DEDUCTIONS, "net_pay"):
            try:
                amount = money(getattr(self, name))
            except PayRunTotalsError as exc:
                raise ReconciliationError(f"payslip {self.payslip_id}: {name}: {exc}") from exc
            if amount < ZERO:
                raise ReconciliationError(
                    f"payslip {self.payslip_id}: {name} must not be negative: {amount}"
                )
            object.__setattr__(self, name, amount)


PENNY = Decimal("0.01")

ROUNDING = "rounding"
NET_ABOVE_GROSS = "net_pay_above_gross_pay"
UNEXPLAINED = "unexplained"


def not_deducted(component: str) -> str:
    return f"{component}_not_deducted"


def deducted_twice(component: str) -> str:
    return f"{component}_deducted_twice"


def cause_for(slip: Payslip, difference: Decimal) -> str:
    """The first cause that fits a difference. Causes are given only where the figures show them.

    A penny either way is rounding. A net pay that is higher by exactly one deduction means
    that deduction was not taken off, and lower by exactly one means it was taken twice. Net pay
    above gross pay is named when nothing more specific fits. Anything else is unexplained and
    is left for a person to look at.
    """
    if abs(difference) <= PENNY:
        return ROUNDING
    for component in DEDUCTIONS:
        amount = getattr(slip, component)
        if amount == ZERO:
            continue
        if difference == amount:
            return not_deducted(component)
        if difference == -amount:
            return deducted_twice(component)
    if slip.net_pay > slip.gross_pay:
        return NET_ABOVE_GROSS
    return UNEXPLAINED


def expected_net(slip: Payslip) -> Decimal:
    """Gross pay less every deduction: what net pay should be."""
    return (
        slip.gross_pay - slip.tax - slip.employee_ni - slip.employee_pension
        - slip.other_deductions
    )


@dataclass(frozen=True)
class Reconciled:
    """A payslip with the net pay its components give and the difference from the stored net."""

    payslip: Payslip
    expected_net: Decimal
    difference: Decimal
    cause: str | None

    @property
    def ok(self) -> bool:
        return self.difference == ZERO


def reconcile_payslip(slip: Payslip) -> Reconciled:
    """Compare stored net pay with gross less deductions. The difference is stored less expected."""
    expected = expected_net(slip)
    difference = slip.net_pay - expected
    cause = None if difference == ZERO else cause_for(slip, difference)
    return Reconciled(slip, expected, difference, cause)
