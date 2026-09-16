"""Pension contribution reconciliation against provider schedules (SNOV-446).

Each pay run, the platform calculates the pension contributions deducted from
workers (employee) and owed by the employer, and a schedule of those
contributions is delivered to the scheme provider. This module reconciles the two
so any difference is explained before month end.

Rules the tests pin down:

* The comparison is per worker and per run, and always *platform minus provider*:
  a positive difference means the platform calculated more than the schedule holds.
* Every worker in the run is shown, including workers assessed as not eligible,
  with their assessment outcome. A worker is never omitted for being ineligible.
* Every difference must be explained by a recorded cause (an opt-out refund, a
  late joiner, and so on). The explanations for a worker must add up to the
  difference exactly, for the employee and the employer amounts separately. A
  difference left over, or an explanation that overshoots, raises
  ``UnexplainedDifferenceError`` and no report is built. There is no "other".
* The schedule's own control totals must equal the sum of its lines. A provider
  file that does not add up is refused before it is used as evidence.
* The platform's calculated totals must equal the totals stored on the pay run, to
  the penny.

This module holds pure functions over plain values, so the rules are testable
without a database. Money handling is shared with ``app.core.pay_run_ni_totals``.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any

from app.core.pay_run_ni_totals import ZERO, PayRunTotalsError, money
from app.core.report_export import csv_bytes, fixed

#: Check codes quoted in errors, so a failure can be found in the logs.
CHECK_STORED = "PEN-REC-01"
CHECK_SCHEDULE = "PEN-REC-02"
CHECK_UNEXPLAINED = "PEN-REC-03"


class PensionReconciliationError(ValueError):
    """An input to the pension reconciliation is not valid."""


class ScheduleTotalsError(PensionReconciliationError):
    """The schedule's control totals do not equal the sum of its lines."""


class PensionTieOutError(PensionReconciliationError):
    """The calculated totals do not equal the totals stored on the pay run."""


class UnexplainedDifferenceError(PensionReconciliationError):
    """A difference between the platform and the schedule has no recorded cause."""


class Outcome(StrEnum):
    """The auto-enrolment assessment outcome for a worker."""

    ELIGIBLE_JOBHOLDER = "eligible_jobholder"
    NON_ELIGIBLE_JOBHOLDER = "non_eligible_jobholder"
    ENTITLED_WORKER = "entitled_worker"


class Cause(StrEnum):
    """Why the platform and the provider schedule differ for a worker."""

    OPT_OUT_REFUND = "opt_out_refund"
    LATE_JOINER = "late_joiner"
    LEAVER = "leaver"
    BACKDATED_CORRECTION = "backdated_correction"
    PROVIDER_ADJUSTMENT = "provider_adjustment"


def _text(name: str, value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise PensionReconciliationError(f"{name} must be a non-empty string")
    return value.strip()


def _amount(name: str, value: Any, *, signed: bool = False) -> Decimal:
    if value is None or value == "":
        raise PensionReconciliationError(f"{name} is missing")
    try:
        amount = money(value)
    except PayRunTotalsError as exc:
        raise PensionReconciliationError(f"{name}: {exc}") from exc
    if amount < ZERO and not signed:
        raise PensionReconciliationError(f"{name} must not be negative: {amount}")
    return amount


@dataclass(frozen=True)
class CalculatedContribution:
    """What the platform calculated for one worker in one pay run."""

    pay_run_id: str
    worker_id: str
    outcome: Outcome
    employee_amount: Decimal
    employer_amount: Decimal

    def __post_init__(self) -> None:
        object.__setattr__(self, "pay_run_id", _text("pay_run_id", self.pay_run_id))
        worker = _text("worker_id", self.worker_id)
        object.__setattr__(self, "worker_id", worker)
        try:
            object.__setattr__(self, "outcome", Outcome(self.outcome))
        except ValueError as exc:
            raise PensionReconciliationError(
                f"{worker}: unknown assessment outcome {self.outcome!r}"
            ) from exc
        for name in ("employee_amount", "employer_amount"):
            object.__setattr__(self, name, _amount(f"{worker} {name}", getattr(self, name)))


@dataclass(frozen=True)
class ScheduleLine:
    """What the delivered provider schedule holds for one worker in one pay run."""

    pay_run_id: str
    worker_id: str
    employee_amount: Decimal
    employer_amount: Decimal

    def __post_init__(self) -> None:
        object.__setattr__(self, "pay_run_id", _text("pay_run_id", self.pay_run_id))
        worker = _text("worker_id", self.worker_id)
        object.__setattr__(self, "worker_id", worker)
        for name in ("employee_amount", "employer_amount"):
            object.__setattr__(self, name, _amount(f"{worker} {name}", getattr(self, name)))


@dataclass(frozen=True)
class Explanation:
    """The part of a worker's difference that one cause accounts for.

    Amounts are signed the same way as the difference (platform minus provider):
    an opt-out refund the provider has taken back but the platform has not is
    negative on the provider side, so positive here.
    """

    pay_run_id: str
    worker_id: str
    cause: Cause
    employee_amount: Decimal
    employer_amount: Decimal
    note: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "pay_run_id", _text("pay_run_id", self.pay_run_id))
        worker = _text("worker_id", self.worker_id)
        object.__setattr__(self, "worker_id", worker)
        try:
            object.__setattr__(self, "cause", Cause(self.cause))
        except ValueError as exc:
            raise PensionReconciliationError(f"{worker}: unknown cause {self.cause!r}") from exc
        for name in ("employee_amount", "employer_amount"):
            value = _amount(f"{worker} {name}", getattr(self, name), signed=True)
            object.__setattr__(self, name, value)
        if self.employee_amount == ZERO and self.employer_amount == ZERO:
            raise PensionReconciliationError(f"{worker}: an explanation must account for an amount")


@dataclass(frozen=True)
class ScheduleTotals:
    """The control totals printed on the provider schedule."""

    employee_total: Decimal
    employer_total: Decimal


def check_schedule_totals(lines: Iterable[ScheduleLine], control: ScheduleTotals) -> None:
    """Raise unless the schedule's control totals equal the sum of its lines.

    A provider schedule that does not add up cannot be used as the other side of a
    reconciliation: any difference found against it could be the schedule's own.
    """
    employee = ZERO
    employer = ZERO
    for line in lines:
        employee += line.employee_amount
        employer += line.employer_amount
    problems: list[str] = []
    pairs = (
        ("employee", employee, _amount("schedule employee_total", control.employee_total)),
        ("employer", employer, _amount("schedule employer_total", control.employer_total)),
    )
    for name, summed, stated in pairs:
        if money(summed) != stated:
            problems.append(
                f"{CHECK_SCHEDULE} {name}: schedule lines {money(summed)} vs control {stated} "
                f"(difference {money(summed) - stated})"
            )
    if problems:
        raise ScheduleTotalsError("; ".join(problems))


@dataclass(frozen=True)
class CauseAmount:
    """One cause's share of a worker's difference."""

    cause: Cause
    employee_amount: Decimal
    employer_amount: Decimal


@dataclass(frozen=True)
class WorkerReconciliation:
    """One worker's row: calculated, scheduled, the difference and its causes."""

    worker_id: str
    outcome: Outcome | None
    calculated_employee: Decimal
    calculated_employer: Decimal
    schedule_employee: Decimal
    schedule_employer: Decimal
    causes: tuple[CauseAmount, ...]
    unexplained_employee: Decimal
    unexplained_employer: Decimal

    @property
    def difference_employee(self) -> Decimal:
        return self.calculated_employee - self.schedule_employee

    @property
    def difference_employer(self) -> Decimal:
        return self.calculated_employer - self.schedule_employer

    @property
    def status(self) -> str:
        """``matched`` when platform and schedule agree, else ``explained``."""
        if not self.causes:
            return "matched"
        return "explained"


def reconcile_worker(
    worker_id: str,
    calculated: CalculatedContribution | None,
    schedule: ScheduleLine | None,
    explanations: Sequence[Explanation],
) -> WorkerReconciliation:
    """Compare one worker's calculated and scheduled amounts and apply their explanations.

    A worker missing from one side counts as zero on that side: a worker the platform
    calculated but the provider never received, or the reverse, is a difference like
    any other and needs a cause. Several explanations for one cause are summed.
    """
    calc_employee = calculated.employee_amount if calculated else ZERO
    calc_employer = calculated.employer_amount if calculated else ZERO
    sched_employee = schedule.employee_amount if schedule else ZERO
    sched_employer = schedule.employer_amount if schedule else ZERO

    by_cause: dict[Cause, list[Decimal]] = defaultdict(lambda: [ZERO, ZERO])
    for explanation in explanations:
        by_cause[explanation.cause][0] += explanation.employee_amount
        by_cause[explanation.cause][1] += explanation.employer_amount
    causes = tuple(
        CauseAmount(cause, money(amounts[0]), money(amounts[1]))
        for cause, amounts in sorted(by_cause.items(), key=lambda item: item[0].value)
    )
    explained_employee = money(sum((c.employee_amount for c in causes), ZERO))
    explained_employer = money(sum((c.employer_amount for c in causes), ZERO))
    return WorkerReconciliation(
        worker_id=worker_id,
        outcome=calculated.outcome if calculated else None,
        calculated_employee=calc_employee,
        calculated_employer=calc_employer,
        schedule_employee=sched_employee,
        schedule_employer=sched_employer,
        causes=causes,
        unexplained_employee=(calc_employee - sched_employee) - explained_employee,
        unexplained_employer=(calc_employer - sched_employer) - explained_employer,
    )
