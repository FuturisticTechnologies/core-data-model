"""Statutory pay recovery and compensation report per pay run (SNOV-443).

For one pay run, the report gives Finance:

* per scheme (SSP, SMP, SPP): the amount paid, the amount recoverable from HMRC,
  the small-employer compensation, and the total claimable;
* a drill-through line for every statutory payment behind each total, citing the
  rate codes used, so every figure can be traced to the rate that produced it;
* an EPS handoff row per scheme, with amounts as fixed two-place strings.

Rules the report holds to, which the tests pin down:

* Every scheme appears in every report, even with no payments. A run with no
  statutory payments shows ``0.00`` per scheme rather than an empty report.
* Scheme totals are the sums of the drill-through lines, so the drill-through
  always adds back to the totals exactly.
* A run's payments must all belong to that run. A duplicate payment id is refused,
  because it would count the same payment twice.
* Totals are checked against the statutory payment evidence in the payroll ledger
  with ``reconcile_to_ledger``. The ledger supplies its own control totals per
  scheme; the report never reads the ledger itself, so the check runs on any
  source a caller gives it.

This module holds pure functions over plain values, so the rules are testable
without a database. Rates come from ``app.core.statutory_recovery``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from app.core.statutory_recovery import (
    PENNY,
    ZERO,
    LineRecovery,
    Scheme,
    StatutoryRecoveryError,
    line_recovery,
    require_money,
    sum_money,
)

#: Scheme order used in every report, so output is stable.
SCHEME_ORDER: tuple[Scheme, ...] = (Scheme.SSP, Scheme.SMP, Scheme.SPP)

#: Column names of the EPS handoff rows. Provisional until checked against the
#: EPS field specification; the names are kept in one place so a change is one edit.
EPS_COLUMNS: tuple[str, ...] = (
    "pay_run_id",
    "scheme",
    "payment_count",
    "worker_count",
    "statutory_paid",
    "recoverable_amount",
    "compensation_amount",
    "total_claimable",
)


class PayRunReportError(ValueError):
    """The payments given to the report cannot form a valid run report."""


class LedgerReconciliationError(ValueError):
    """The report does not tie to the payroll ledger's statutory evidence."""


@dataclass(frozen=True)
class StatutoryPayment:
    """One statutory payment (SSP, SMP or SPP) made to a worker in a pay run."""

    payment_id: str
    pay_run_id: str
    worker_id: str
    scheme: Scheme
    amount: Decimal
    period_date: date

    def __post_init__(self) -> None:
        for field in ("payment_id", "pay_run_id", "worker_id"):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                raise PayRunReportError(f"{field} must be a non-empty string")
        try:
            scheme = Scheme(self.scheme)
        except ValueError as exc:
            raise PayRunReportError(f"unknown statutory scheme: {self.scheme!r}") from exc
        object.__setattr__(self, "scheme", scheme)
        amount = require_money(self.amount)
        if amount < ZERO:
            raise PayRunReportError(
                f"payment {self.payment_id} is negative; reversals belong in the ledger"
            )
        object.__setattr__(self, "amount", amount)
        if not isinstance(self.period_date, date):
            raise PayRunReportError(f"payment {self.payment_id} has no period date")


@dataclass(frozen=True)
class DrillLine:
    """One payment behind a scheme total, with the rates used to recover it."""

    pay_run_id: str
    payment_id: str
    worker_id: str
    scheme: Scheme
    period_date: date
    amount: Decimal
    recoverable: Decimal
    compensation: Decimal
    recovery_rate_code: str | None
    recovery_percent: Decimal | None
    compensation_rate_code: str | None
    compensation_percent: Decimal | None

    @property
    def claimable(self) -> Decimal:
        return self.recoverable + self.compensation


@dataclass(frozen=True)
class SchemeTotals:
    """The totals for one scheme in one pay run."""

    scheme: Scheme
    payment_count: int
    worker_count: int
    statutory_paid: Decimal
    recoverable: Decimal
    compensation: Decimal

    @property
    def claimable(self) -> Decimal:
        return self.recoverable + self.compensation


@dataclass(frozen=True)
class PayRunReport:
    """The statutory recovery and compensation report for one pay run."""

    pay_run_id: str
    small_employer: bool
    schemes: tuple[SchemeTotals, ...]
    lines: tuple[DrillLine, ...]

    def scheme(self, scheme: Scheme) -> SchemeTotals:
        for totals in self.schemes:
            if totals.scheme is scheme:
                return totals
        raise KeyError(f"no totals for scheme {scheme}")

    @property
    def statutory_paid(self) -> Decimal:
        return sum_money(t.statutory_paid for t in self.schemes)

    @property
    def recoverable(self) -> Decimal:
        return sum_money(t.recoverable for t in self.schemes)

    @property
    def compensation(self) -> Decimal:
        return sum_money(t.compensation for t in self.schemes)

    @property
    def claimable(self) -> Decimal:
        return self.recoverable + self.compensation


def _line_for(payment: StatutoryPayment, calc: LineRecovery) -> DrillLine:
    return DrillLine(
        pay_run_id=payment.pay_run_id,
        payment_id=payment.payment_id,
        worker_id=payment.worker_id,
        scheme=payment.scheme,
        period_date=payment.period_date,
        amount=payment.amount,
        recoverable=calc.recoverable,
        compensation=calc.compensation,
        recovery_rate_code=calc.recovery_rate.code if calc.recovery_rate else None,
        recovery_percent=calc.recovery_rate.percent if calc.recovery_rate else None,
        compensation_rate_code=calc.compensation_rate.code if calc.compensation_rate else None,
        compensation_percent=calc.compensation_rate.percent if calc.compensation_rate else None,
    )


def build_pay_run_report(
    pay_run_id: str,
    payments: Iterable[StatutoryPayment],
    *,
    small_employer: bool,
) -> PayRunReport:
    """Build the report for ``pay_run_id`` from its statutory payments.

    A run with no payments returns every scheme at zero, with no drill-through
    lines. Payments for another run, duplicate payment ids, and rates that are not
    in force on a payment's period date all raise.
    """
    if not isinstance(pay_run_id, str) or not pay_run_id.strip():
        raise PayRunReportError("pay_run_id must be a non-empty string")

    seen: set[str] = set()
    lines: list[DrillLine] = []
    for payment in payments:
        if payment.pay_run_id != pay_run_id:
            raise PayRunReportError(
                f"payment {payment.payment_id} belongs to run {payment.pay_run_id}, "
                f"not {pay_run_id}"
            )
        if payment.payment_id in seen:
            raise PayRunReportError(f"duplicate payment id {payment.payment_id}")
        seen.add(payment.payment_id)
        calc = line_recovery(
            payment.scheme,
            payment.amount,
            payment.period_date,
            small_employer=small_employer,
        )
        lines.append(_line_for(payment, calc))

    lines.sort(
        key=lambda line: (SCHEME_ORDER.index(line.scheme), line.period_date, line.payment_id)
    )

    schemes: list[SchemeTotals] = []
    for scheme in SCHEME_ORDER:
        rows = [line for line in lines if line.scheme is scheme]
        schemes.append(
            SchemeTotals(
                scheme=scheme,
                payment_count=len(rows),
                worker_count=len({row.worker_id for row in rows}),
                statutory_paid=sum_money(row.amount for row in rows),
                recoverable=sum_money(row.recoverable for row in rows),
                compensation=sum_money(row.compensation for row in rows),
            )
        )

    return PayRunReport(
        pay_run_id=pay_run_id,
        small_employer=small_employer,
        schemes=tuple(schemes),
        lines=tuple(lines),
    )


@dataclass(frozen=True)
class LedgerMismatch:
    """A scheme whose report total differs from the ledger's control total."""

    scheme: Scheme
    report_paid: Decimal
    ledger_paid: Decimal

    @property
    def difference(self) -> Decimal:
        return self.report_paid - self.ledger_paid

    def __str__(self) -> str:
        return (
            f"{self.scheme} statutory paid: report {self.report_paid} "
            f"vs ledger {self.ledger_paid} (difference {self.difference})"
        )


def reconcile_to_ledger(
    report: PayRunReport,
    ledger_paid_by_scheme: Mapping[Any, Any],
) -> list[LedgerMismatch]:
    """Compare each scheme's paid total with the ledger's control total.

    ``ledger_paid_by_scheme`` must give a value for all three schemes, zero where
    the ledger holds no payments, so a missing scheme cannot pass silently. Returns
    every mismatch; an empty list means the report ties to the ledger to the penny.
    """
    normalised: dict[Scheme, Decimal] = {}
    for key, value in ledger_paid_by_scheme.items():
        try:
            scheme = Scheme(key)
        except ValueError as exc:
            raise LedgerReconciliationError(f"unknown ledger scheme: {key!r}") from exc
        normalised[scheme] = require_money(value, field=f"ledger {scheme} total")

    missing = [s for s in SCHEME_ORDER if s not in normalised]
    if missing:
        raise LedgerReconciliationError(
            "ledger control totals missing for: " + ", ".join(str(s) for s in missing)
        )

    mismatches: list[LedgerMismatch] = []
    for scheme in SCHEME_ORDER:
        report_paid = report.scheme(scheme).statutory_paid
        ledger_paid = normalised[scheme]
        if report_paid != ledger_paid:
            mismatches.append(
                LedgerMismatch(scheme=scheme, report_paid=report_paid, ledger_paid=ledger_paid)
            )
    return mismatches


def assert_reconciled(report: PayRunReport, ledger_paid_by_scheme: Mapping[Any, Any]) -> None:
    """Raise ``LedgerReconciliationError`` if any scheme does not tie to the ledger."""
    mismatches = reconcile_to_ledger(report, ledger_paid_by_scheme)
    if mismatches:
        raise LedgerReconciliationError("; ".join(str(m) for m in mismatches))


def eps_handoff_rows(report: PayRunReport) -> list[dict[str, str]]:
    """One row per scheme, in EPS column order, with amounts as two-place strings."""

    def fixed(value: Decimal) -> str:
        return f"{value.quantize(PENNY):.2f}"

    rows: list[dict[str, str]] = []
    for totals in report.schemes:
        rows.append(
            {
                "pay_run_id": report.pay_run_id,
                "scheme": str(totals.scheme),
                "payment_count": str(totals.payment_count),
                "worker_count": str(totals.worker_count),
                "statutory_paid": fixed(totals.statutory_paid),
                "recoverable_amount": fixed(totals.recoverable),
                "compensation_amount": fixed(totals.compensation),
                "total_claimable": fixed(totals.claimable),
            }
        )
    return rows


__all__ = [
    "EPS_COLUMNS",
    "SCHEME_ORDER",
    "DrillLine",
    "LedgerMismatch",
    "LedgerReconciliationError",
    "PayRunReport",
    "PayRunReportError",
    "SchemeTotals",
    "StatutoryPayment",
    "StatutoryRecoveryError",
    "assert_reconciled",
    "build_pay_run_report",
    "eps_handoff_rows",
    "reconcile_to_ledger",
]
