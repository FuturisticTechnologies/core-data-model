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
        if self.difference_employee == ZERO and self.difference_employer == ZERO:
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


#: Names of the stored pay run totals the calculated contributions must tie to.
STORED_EMPLOYEE = "employee_pension_total"
STORED_EMPLOYER = "employer_pension_total"


@dataclass(frozen=True)
class CauseTotal:
    """One cause's share of the run difference."""

    cause: Cause
    worker_count: int
    employee_amount: Decimal
    employer_amount: Decimal


@dataclass(frozen=True)
class RunReconciliation:
    """The pension reconciliation for one pay run."""

    pay_run_id: str
    workers: tuple[WorkerReconciliation, ...]
    cause_totals: tuple[CauseTotal, ...]

    def _sum(self, field: str) -> Decimal:
        return money(sum((getattr(w, field) for w in self.workers), ZERO))

    @property
    def calculated_employee(self) -> Decimal:
        return self._sum("calculated_employee")

    @property
    def calculated_employer(self) -> Decimal:
        return self._sum("calculated_employer")

    @property
    def schedule_employee(self) -> Decimal:
        return self._sum("schedule_employee")

    @property
    def schedule_employer(self) -> Decimal:
        return self._sum("schedule_employer")

    @property
    def difference_employee(self) -> Decimal:
        return self.calculated_employee - self.schedule_employee

    @property
    def difference_employer(self) -> Decimal:
        return self.calculated_employer - self.schedule_employer

    @property
    def outcome_counts(self) -> dict[Outcome, int]:
        """Workers per assessment outcome. Ineligible workers are counted, not dropped."""
        counts: dict[Outcome, int] = dict.fromkeys(Outcome, 0)
        for worker in self.workers:
            if worker.outcome is not None:
                counts[worker.outcome] += 1
        return counts


def tie_out_stored(
    calculated: Iterable[CalculatedContribution], stored_totals: Mapping[str, Any]
) -> None:
    """Raise unless the calculated contributions equal the totals stored on the pay run."""
    employee = ZERO
    employer = ZERO
    for item in calculated:
        employee += item.employee_amount
        employer += item.employer_amount
    problems: list[str] = []
    for name, key, summed in (
        ("employee", STORED_EMPLOYEE, employee),
        ("employer", STORED_EMPLOYER, employer),
    ):
        if key not in stored_totals:
            raise PensionReconciliationError(f"stored run has no {key}")
        stored = _amount(f"stored {key}", stored_totals[key])
        if money(summed) != stored:
            problems.append(
                f"{CHECK_STORED} {name}: stored {stored} vs calculated {money(summed)} "
                f"(difference {stored - money(summed)})"
            )
    if problems:
        raise PensionTieOutError("; ".join(problems))


def _index(items: Iterable[Any], pay_run_id: str, label: str) -> dict[str, Any]:
    indexed: dict[str, Any] = {}
    for item in items:
        if item.pay_run_id != pay_run_id:
            raise PensionReconciliationError(
                f"{label} for {item.worker_id} belongs to run {item.pay_run_id}, not {pay_run_id}"
            )
        if item.worker_id in indexed:
            raise PensionReconciliationError(f"{item.worker_id} appears twice in the {label}s")
        indexed[item.worker_id] = item
    return indexed


def build_reconciliation(
    pay_run_id: str,
    calculated: Iterable[CalculatedContribution],
    schedule: Iterable[ScheduleLine],
    explanations: Iterable[Explanation] = (),
    *,
    stored_totals: Mapping[str, Any],
    schedule_totals: ScheduleTotals,
) -> RunReconciliation:
    """Reconcile one pay run's calculated contributions against its provider schedule.

    Raises if the schedule does not add up to its control totals, if the calculated
    totals do not tie to the stored pay run totals, or if any difference is left
    without a cause. Otherwise every worker in the run, eligible or not, is in the
    result.
    """
    pay_run_id = _text("pay_run_id", pay_run_id)
    calculated_list = list(calculated)
    schedule_list = list(schedule)
    calc_by_worker = _index(calculated_list, pay_run_id, "calculated line")
    sched_by_worker = _index(schedule_list, pay_run_id, "schedule line")

    check_schedule_totals(schedule_list, schedule_totals)
    tie_out_stored(calculated_list, stored_totals)

    explained: dict[str, list[Explanation]] = defaultdict(list)
    for explanation in explanations:
        if explanation.pay_run_id != pay_run_id:
            raise PensionReconciliationError(
                f"explanation for {explanation.worker_id} belongs to run "
                f"{explanation.pay_run_id}, not {pay_run_id}"
            )
        worker_id = explanation.worker_id
        if worker_id not in calc_by_worker and worker_id not in sched_by_worker:
            raise PensionReconciliationError(
                f"explanation for {worker_id}, who is in neither the run nor the schedule"
            )
        explained[explanation.worker_id].append(explanation)

    workers = tuple(
        reconcile_worker(
            worker_id,
            calc_by_worker.get(worker_id),
            sched_by_worker.get(worker_id),
            explained.get(worker_id, []),
        )
        for worker_id in sorted(set(calc_by_worker) | set(sched_by_worker))
    )

    unexplained = [
        f"{CHECK_UNEXPLAINED} {w.worker_id}: employee {w.unexplained_employee}, "
        f"employer {w.unexplained_employer} not accounted for"
        for w in workers
        if w.unexplained_employee != ZERO or w.unexplained_employer != ZERO
    ]
    if unexplained:
        raise UnexplainedDifferenceError("; ".join(unexplained))

    totals: dict[Cause, list[Any]] = {}
    for worker in workers:
        for item in worker.causes:
            entry = totals.setdefault(item.cause, [0, ZERO, ZERO])
            entry[0] += 1
            entry[1] += item.employee_amount
            entry[2] += item.employer_amount
    cause_totals = tuple(
        CauseTotal(cause, entry[0], money(entry[1]), money(entry[2]))
        for cause, entry in sorted(totals.items(), key=lambda item: item[0].value)
    )
    return RunReconciliation(pay_run_id=pay_run_id, workers=workers, cause_totals=cause_totals)


EXPORT_COLUMNS: tuple[str, ...] = (
    "row_type",
    "pay_run_id",
    "worker_id",
    "assessment_outcome",
    "calculated_employee",
    "calculated_employer",
    "schedule_employee",
    "schedule_employer",
    "difference_employee",
    "difference_employer",
    "status",
    "causes",
    "cause_detail",
    "worker_count",
)


def export_rows(report: RunReconciliation) -> list[dict[str, str]]:
    """One row per worker, one per cause, then the run total.

    The ``cause`` rows give each cause's share of the run difference, so the cause
    rows add up to the ``run_total`` difference. ``cause_detail`` on a worker row
    reads ``cause=employee/employer`` for each cause, signed like the difference.
    """
    rows: list[dict[str, str]] = []
    for worker in report.workers:
        rows.append(
            {
                "row_type": "worker",
                "pay_run_id": report.pay_run_id,
                "worker_id": worker.worker_id,
                "assessment_outcome": str(worker.outcome) if worker.outcome else "",
                "calculated_employee": fixed(worker.calculated_employee),
                "calculated_employer": fixed(worker.calculated_employer),
                "schedule_employee": fixed(worker.schedule_employee),
                "schedule_employer": fixed(worker.schedule_employer),
                "difference_employee": fixed(worker.difference_employee),
                "difference_employer": fixed(worker.difference_employer),
                "status": worker.status,
                "causes": ";".join(str(c.cause) for c in worker.causes),
                "cause_detail": ";".join(
                    f"{c.cause}={fixed(c.employee_amount)}/{fixed(c.employer_amount)}"
                    for c in worker.causes
                ),
            }
        )
    for total in report.cause_totals:
        rows.append(
            {
                "row_type": "cause",
                "pay_run_id": report.pay_run_id,
                "difference_employee": fixed(total.employee_amount),
                "difference_employer": fixed(total.employer_amount),
                "causes": str(total.cause),
                "worker_count": str(total.worker_count),
            }
        )
    rows.append(
        {
            "row_type": "run_total",
            "pay_run_id": report.pay_run_id,
            "calculated_employee": fixed(report.calculated_employee),
            "calculated_employer": fixed(report.calculated_employer),
            "schedule_employee": fixed(report.schedule_employee),
            "schedule_employer": fixed(report.schedule_employer),
            "difference_employee": fixed(report.difference_employee),
            "difference_employer": fixed(report.difference_employer),
            "worker_count": str(len(report.workers)),
        }
    )
    return rows


def export_csv(report: RunReconciliation) -> bytes:
    """The reconciliation as the finance CSV (UTF-8 with BOM, every field quoted)."""
    return csv_bytes(EXPORT_COLUMNS, export_rows(report))


__all__ = [
    "CHECK_SCHEDULE",
    "CHECK_STORED",
    "CHECK_UNEXPLAINED",
    "EXPORT_COLUMNS",
    "CalculatedContribution",
    "Cause",
    "CauseAmount",
    "CauseTotal",
    "Explanation",
    "Outcome",
    "PensionReconciliationError",
    "PensionTieOutError",
    "RunReconciliation",
    "ScheduleLine",
    "ScheduleTotals",
    "ScheduleTotalsError",
    "UnexplainedDifferenceError",
    "WorkerReconciliation",
    "build_reconciliation",
    "check_schedule_totals",
    "export_csv",
    "export_rows",
    "reconcile_worker",
    "tie_out_stored",
]
