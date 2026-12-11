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
