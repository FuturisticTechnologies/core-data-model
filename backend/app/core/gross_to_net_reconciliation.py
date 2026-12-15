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


@dataclass(frozen=True)
class RunSummary:
    """Totals and exceptions for one pay run."""

    pay_run_id: str
    frequency: str
    payslips: int
    gross_pay: Decimal
    tax: Decimal
    employee_ni: Decimal
    employee_pension: Decimal
    other_deductions: Decimal
    net_pay: Decimal
    expected_net: Decimal
    exceptions: int

    @property
    def difference(self) -> Decimal:
        return self.net_pay - self.expected_net


@dataclass(frozen=True)
class GrossToNet:
    """Every payslip reconciled, with the exceptions and the summaries."""

    reconciled: tuple[Reconciled, ...]
    runs: tuple[RunSummary, ...]

    @property
    def exceptions(self) -> tuple[Reconciled, ...]:
        return tuple(r for r in self.reconciled if not r.ok)

    def by_frequency(self) -> dict[str, dict[str, Decimal | int]]:
        """Payslips, exceptions and totals for each frequency. All four always appear."""
        out: dict[str, dict[str, Decimal | int]] = {
            f: {"runs": 0, "payslips": 0, "exceptions": 0, "gross_pay": ZERO, "net_pay": ZERO,
                "expected_net": ZERO}
            for f in FREQUENCIES
        }
        for run in self.runs:
            row = out[run.frequency]
            row["runs"] += 1
            row["payslips"] += run.payslips
            row["exceptions"] += run.exceptions
            row["gross_pay"] += run.gross_pay
            row["net_pay"] += run.net_pay
            row["expected_net"] += run.expected_net
        return out


def reconcile(payslips: Iterable[Payslip]) -> GrossToNet:
    """Reconcile every payslip and summarise each pay run.

    A payslip listed twice, an employee with two payslips in one run, or a run that mixes pay
    frequencies stops the check: they are defects to be looked at, not rows to skip.
    """
    payslips = list(payslips)
    ids = [p.payslip_id for p in payslips]
    if len(set(ids)) != len(ids):
        raise ReconciliationError("a payslip is listed more than once")
    pairs = [(p.pay_run_id, p.employee_id) for p in payslips]
    if len(set(pairs)) != len(pairs):
        raise ReconciliationError("an employee has more than one payslip in a pay run")
    frequencies: dict[str, set[str]] = defaultdict(set)
    for slip in payslips:
        frequencies[slip.pay_run_id].add(slip.frequency)
    for run_id, found in frequencies.items():
        if len(found) > 1:
            names = ", ".join(sorted(found))
            raise ReconciliationError(f"run {run_id} mixes pay frequencies: {names}")
    reconciled = tuple(
        reconcile_payslip(p) for p in sorted(payslips, key=lambda p: (p.pay_run_id, p.employee_id))
    )
    return GrossToNet(reconciled, _summaries(reconciled))


def _total(items: list[Reconciled], name: str) -> Decimal:
    return money(sum((getattr(i.payslip, name) for i in items), ZERO))


def _summaries(reconciled: Iterable[Reconciled]) -> tuple[RunSummary, ...]:
    groups: dict[str, list[Reconciled]] = defaultdict(list)
    for item in reconciled:
        groups[item.payslip.pay_run_id].append(item)
    runs = []
    for run_id, items in groups.items():
        runs.append(
            RunSummary(
                pay_run_id=run_id,
                frequency=items[0].payslip.frequency,
                payslips=len(items),
                gross_pay=_total(items, "gross_pay"),
                tax=_total(items, "tax"),
                employee_ni=_total(items, "employee_ni"),
                employee_pension=_total(items, "employee_pension"),
                other_deductions=_total(items, "other_deductions"),
                net_pay=_total(items, "net_pay"),
                expected_net=money(sum((i.expected_net for i in items), ZERO)),
                exceptions=sum(1 for i in items if not i.ok),
            )
        )
    order = {f: n for n, f in enumerate(FREQUENCIES)}
    return tuple(sorted(runs, key=lambda r: (order[r.frequency], r.pay_run_id)))


EXCEPTION_COLUMNS: tuple[str, ...] = (
    "pay_run_id", "frequency", "employee_id", "payslip_id", "gross_pay", "tax", "employee_ni",
    "employee_pension", "other_deductions", "net_pay", "expected_net", "difference", "cause",
)
RUN_COLUMNS: tuple[str, ...] = (
    "pay_run_id", "frequency", "payslips", "gross_pay", "tax", "employee_ni", "employee_pension",
    "other_deductions", "net_pay", "expected_net", "difference", "exceptions",
)
FREQUENCY_COLUMNS: tuple[str, ...] = (
    "frequency", "runs", "payslips", "exceptions", "gross_pay", "net_pay", "expected_net",
    "difference",
)


def exception_rows(result: GrossToNet) -> list[dict[str, str]]:
    """One row per payslip that does not add up, by run then employee. Empty when all do."""
    return [
        {
            "pay_run_id": r.payslip.pay_run_id,
            "frequency": r.payslip.frequency,
            "employee_id": r.payslip.employee_id,
            "payslip_id": r.payslip.payslip_id,
            "gross_pay": fixed(r.payslip.gross_pay),
            "tax": fixed(r.payslip.tax),
            "employee_ni": fixed(r.payslip.employee_ni),
            "employee_pension": fixed(r.payslip.employee_pension),
            "other_deductions": fixed(r.payslip.other_deductions),
            "net_pay": fixed(r.payslip.net_pay),
            "expected_net": fixed(r.expected_net),
            "difference": fixed(r.difference),
            "cause": r.cause or "",
        }
        for r in result.exceptions
    ]


def run_rows(result: GrossToNet) -> list[dict[str, str]]:
    """One row per pay run: totals and the number of exceptions, ordered by frequency then run."""
    return [
        {
            "pay_run_id": s.pay_run_id,
            "frequency": s.frequency,
            "payslips": str(s.payslips),
            "gross_pay": fixed(s.gross_pay),
            "tax": fixed(s.tax),
            "employee_ni": fixed(s.employee_ni),
            "employee_pension": fixed(s.employee_pension),
            "other_deductions": fixed(s.other_deductions),
            "net_pay": fixed(s.net_pay),
            "expected_net": fixed(s.expected_net),
            "difference": fixed(s.difference),
            "exceptions": str(s.exceptions),
        }
        for s in result.runs
    ]


def frequency_rows(result: GrossToNet) -> list[dict[str, str]]:
    """One row for each of the four pay frequencies, including those with no pay runs."""
    rows = []
    for frequency, row in result.by_frequency().items():
        rows.append(
            {
                "frequency": frequency,
                "runs": str(row["runs"]),
                "payslips": str(row["payslips"]),
                "exceptions": str(row["exceptions"]),
                "gross_pay": fixed(row["gross_pay"]),
                "net_pay": fixed(row["net_pay"]),
                "expected_net": fixed(row["expected_net"]),
                "difference": fixed(row["net_pay"] - row["expected_net"]),
            }
        )
    return rows


def exceptions_csv(result: GrossToNet) -> bytes:
    """The exceptions in the shared finance CSV format (UTF-8 with BOM, every field quoted)."""
    return csv_bytes(EXCEPTION_COLUMNS, exception_rows(result))


def runs_csv(result: GrossToNet) -> bytes:
    return csv_bytes(RUN_COLUMNS, run_rows(result))


def frequencies_csv(result: GrossToNet) -> bytes:
    return csv_bytes(FREQUENCY_COLUMNS, frequency_rows(result))


__all__ = [
    "CHECK_CODE",
    "DEDUCTIONS",
    "EXCEPTION_COLUMNS",
    "FREQUENCIES",
    "FREQUENCY_COLUMNS",
    "NET_ABOVE_GROSS",
    "ROUNDING",
    "RUN_COLUMNS",
    "UNEXPLAINED",
    "GrossToNet",
    "Payslip",
    "Reconciled",
    "ReconciliationError",
    "RunSummary",
    "cause_for",
    "deducted_twice",
    "exception_rows",
    "exceptions_csv",
    "expected_net",
    "frequencies_csv",
    "frequency_rows",
    "not_deducted",
    "reconcile",
    "reconcile_payslip",
    "run_rows",
    "runs_csv",
]
