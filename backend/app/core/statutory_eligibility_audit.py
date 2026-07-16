"""SSP and SMP eligibility audit by employee (SNOV-460).

For every employee with a statutory payment, this checks the earnings test for the
payment against the rates in force for its period, and lists the employees whose
result changed after the 2026/27 reference data was loaded, with the reason.

The test is on average weekly earnings against the lower earnings limit (LEL):

* **SMP and SPP**: eligible if average weekly earnings are at or above the LEL in force
  on the test date.
* **SSP**: the same test applied until 5 April 2026. From 6 April 2026 there is no
  earnings test for SSP, so every worker meets it on earnings.

Pure functions over plain values, so the rules can be checked without a database. The
reference rows are the same effective-dated rows the change log reads
(``app.core.reference_change_log``).
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from app.core.pay_run_ni_totals import money
from app.core.reference_change_log import ReferenceRow
from app.core.report_export import csv_bytes

LEL_CODE = "LEL_WEEKLY"

#: SSP has an earnings test up to and including this date. From the next day it has none.
SSP_EARNINGS_TEST_LAST_DAY = date(2026, 4, 5)

SCHEMES: tuple[str, ...] = ("SSP", "SMP", "SPP")


class AuditError(ValueError):
    """Bad input to the eligibility audit."""


class Result(StrEnum):
    ELIGIBLE = "eligible"
    NOT_ELIGIBLE = "not_eligible"
    NOT_TESTABLE = "not_testable"


class Reason(StrEnum):
    """Why a result is what it is, or why it changed."""

    AT_OR_ABOVE_LEL = "average_weekly_earnings_at_or_above_lel"
    BELOW_LEL = "average_weekly_earnings_below_lel"
    NO_EARNINGS_TEST = "ssp_has_no_earnings_test_from_6_april_2026"
    NO_LEL_IN_FORCE = "no_lel_in_force_for_the_test_date"
    LEL_NOT_LOADED = "lel_not_loaded_for_the_period"
    SSP_TEST_REMOVED = "ssp_earnings_test_removed"
    LEL_CHANGED = "lel_changed"
    OTHER = "other"


def _text(name: str, value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise AuditError(f"{name} must be a non-empty string")
    return value.strip()


@dataclass(frozen=True)
class StatutoryPayment:
    """A statutory payment to test: who, which scheme, the test date and their earnings."""

    payment_id: str
    employee_id: str
    scheme: str
    test_date: date
    average_weekly_earnings: Decimal

    def __post_init__(self) -> None:
        object.__setattr__(self, "payment_id", _text("payment_id", self.payment_id))
        object.__setattr__(self, "employee_id", _text("employee_id", self.employee_id))
        scheme = _text("scheme", self.scheme).upper()
        if scheme not in SCHEMES:
            raise AuditError(f"scheme must be one of {', '.join(SCHEMES)}: {self.scheme!r}")
        object.__setattr__(self, "scheme", scheme)
        try:
            object.__setattr__(
                self, "average_weekly_earnings", money(self.average_weekly_earnings)
            )
        except ValueError as exc:
            raise AuditError(f"payment {self.payment_id}: {exc}") from exc


@dataclass(frozen=True)
class Evaluation:
    """The result of the earnings test for a payment, and the limit it used."""

    result: Result
    reason: Reason
    lel: Decimal | None


def lel_rows(rows: Iterable[ReferenceRow]) -> list[ReferenceRow]:
    return [r for r in rows if r.code == LEL_CODE]


def lel_in_force(rows: Iterable[ReferenceRow], on: date) -> Decimal | None:
    """The LEL whose effective period covers ``on``, or ``None`` if none does.

    Two rows covering the same day is a defect in the data and stops the audit.
    """
    covering = [
        r for r in lel_rows(rows)
        if r.effective_from <= on and (r.effective_to is None or on <= r.effective_to)
    ]
    if len(covering) > 1:
        raise AuditError(f"{len(covering)} {LEL_CODE} rows cover {on.isoformat()}")
    return covering[0].value if covering else None


def lel_carried_forward(rows: Iterable[ReferenceRow], on: date) -> Decimal | None:
    """The most recent LEL that started on or before ``on``, even if its period has ended.

    This is what a system without the new tax year's rows can do: keep using the last
    figure it has. It is used only to reconstruct the result before the 2026/27 load.
    """
    started = [r for r in lel_rows(rows) if r.effective_from <= on]
    return max(started, key=lambda r: r.effective_from).value if started else None


def _test(payment: StatutoryPayment, lel: Decimal | None, missing: Reason) -> Evaluation:
    if lel is None:
        return Evaluation(Result.NOT_TESTABLE, missing, None)
    if payment.average_weekly_earnings >= lel:
        return Evaluation(Result.ELIGIBLE, Reason.AT_OR_ABOVE_LEL, lel)
    return Evaluation(Result.NOT_ELIGIBLE, Reason.BELOW_LEL, lel)


def evaluate_after_load(
    payment: StatutoryPayment, rows: Iterable[ReferenceRow]
) -> Evaluation:
    """The result under the rules and rates in force for the test date. Never a guess.

    SSP from 6 April 2026 has no earnings test. Otherwise the LEL must be in force for
    the date; if no row covers it the payment is ``not_testable``, because comparing
    earnings with a figure that is not in the data would be a guess.
    """
    if payment.scheme == "SSP" and payment.test_date > SSP_EARNINGS_TEST_LAST_DAY:
        return Evaluation(Result.ELIGIBLE, Reason.NO_EARNINGS_TEST, None)
    return _test(payment, lel_in_force(rows, payment.test_date), Reason.NO_LEL_IN_FORCE)


def evaluate_before_load(
    payment: StatutoryPayment, rows: Iterable[ReferenceRow]
) -> Evaluation:
    """The result before the 2026/27 load: the old rule for SSP and the last LEL carried on."""
    return _test(
        payment, lel_carried_forward(rows, payment.test_date), Reason.NO_LEL_IN_FORCE
    )


def rows_before_load(rows: Iterable[ReferenceRow], loaded_tax_year: str) -> list[ReferenceRow]:
    """The rows that were already loaded before ``loaded_tax_year`` was added."""
    return [r for r in rows if r.tax_year < loaded_tax_year]


@dataclass(frozen=True)
class Audited:
    """One payment with its result before and after the load, and the reason for any change."""

    payment: StatutoryPayment
    before: Evaluation
    after: Evaluation
    reason: Reason | None

    @property
    def changed(self) -> bool:
        return self.before.result != self.after.result


def _change_reason(before: Evaluation, after: Evaluation) -> Reason:
    if after.reason == Reason.NO_EARNINGS_TEST:
        return Reason.SSP_TEST_REMOVED
    if after.result == Result.NOT_TESTABLE:
        return Reason.LEL_NOT_LOADED
    if before.lel is not None and after.lel is not None and before.lel != after.lel:
        return Reason.LEL_CHANGED
    return Reason.OTHER


@dataclass(frozen=True)
class EligibilityAudit:
    loaded_tax_year: str
    audited: tuple[Audited, ...]

    @property
    def changes(self) -> tuple[Audited, ...]:
        return tuple(a for a in self.audited if a.changed)

    def count(self, result: Result, *, after: bool = True) -> int:
        return sum(1 for a in self.audited if (a.after if after else a.before).result == result)


def audit_eligibility(
    payments: Iterable[StatutoryPayment],
    rows: Iterable[ReferenceRow],
    loaded_tax_year: str = "2026/27",
) -> EligibilityAudit:
    """Test every payment before and after the load and give each change its reason.

    A payment listed twice is refused. A result that did not change has no reason.
    """
    payments, rows = list(payments), list(rows)
    ids = [p.payment_id for p in payments]
    if len(set(ids)) != len(ids):
        raise AuditError("a payment is listed more than once")
    earlier = rows_before_load(rows, loaded_tax_year)
    audited = []
    for payment in sorted(payments, key=lambda p: (p.employee_id, p.test_date, p.payment_id)):
        before = evaluate_before_load(payment, earlier)
        after = evaluate_after_load(payment, rows)
        reason = _change_reason(before, after) if before.result != after.result else None
        audited.append(Audited(payment, before, after, reason))
    return EligibilityAudit(loaded_tax_year, tuple(audited))


AUDIT_COLUMNS: tuple[str, ...] = (
    "employee_id", "payment_id", "scheme", "test_date", "average_weekly_earnings",
    "lel_before", "result_before", "lel_after", "result_after", "changed", "reason",
)


def _fixed(value: Decimal | None) -> str:
    return "" if value is None else f"{value:.2f}"


def audit_rows(audit: EligibilityAudit, changes_only: bool = False) -> list[dict[str, str]]:
    """One row per payment, ordered by employee. ``reason`` is empty when nothing changed."""
    source = audit.changes if changes_only else audit.audited
    return [
        {
            "employee_id": a.payment.employee_id,
            "payment_id": a.payment.payment_id,
            "scheme": a.payment.scheme,
            "test_date": a.payment.test_date.isoformat(),
            "average_weekly_earnings": _fixed(a.payment.average_weekly_earnings),
            "lel_before": _fixed(a.before.lel),
            "result_before": a.before.result.value,
            "lel_after": _fixed(a.after.lel),
            "result_after": a.after.result.value,
            "changed": "yes" if a.changed else "no",
            "reason": a.reason.value if a.reason else "",
        }
        for a in source
    ]


def audit_csv(audit: EligibilityAudit, changes_only: bool = False) -> bytes:
    """The audit in the shared finance CSV format (UTF-8 with BOM, every field quoted)."""
    return csv_bytes(AUDIT_COLUMNS, audit_rows(audit, changes_only))


__all__ = [
    "AUDIT_COLUMNS",
    "LEL_CODE",
    "SCHEMES",
    "SSP_EARNINGS_TEST_LAST_DAY",
    "AuditError",
    "Audited",
    "EligibilityAudit",
    "Evaluation",
    "Reason",
    "Result",
    "StatutoryPayment",
    "audit_csv",
    "audit_eligibility",
    "audit_rows",
    "evaluate_after_load",
    "evaluate_before_load",
    "lel_carried_forward",
    "lel_in_force",
    "lel_rows",
    "rows_before_load",
]
