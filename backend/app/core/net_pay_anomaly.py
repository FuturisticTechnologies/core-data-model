"""Pay run anomaly report for net pay movement (SNOV-458).

Compares each employee's net pay with the previous pay run and flags the movements
that are bigger than an agreed threshold. Each flag is given one reason: a new
starter, a leaver, a rate change, or unexplained. For every run the report gives the
number of employees flagged and the total value of the flagged movements.

Pure functions over plain values, so the rules can be checked without a database.
Money handling is shared with ``app.core.pay_run_ni_totals`` (floats are refused).
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum
from itertools import pairwise
from typing import Any

from app.core.pay_run_ni_totals import ZERO, money
from app.core.report_export import csv_bytes

HUNDRED = Decimal(100)
PERCENT_PLACES = Decimal("0.01")
DEFAULT_THRESHOLD_PERCENT = Decimal("10.00")
CHECK_CODE = "PR-ANOM-01"


class AnomalyError(ValueError):
    """Bad input to the net pay anomaly report."""


class AnomalyTieOutError(AnomalyError):
    """The movements do not add up to the change in the run's net pay."""


class Reason(StrEnum):
    """Why a movement happened, in the order they are tried."""

    NEW_STARTER = "new_starter"
    LEAVER = "leaver"
    RATE_CHANGE = "rate_change"
    UNEXPLAINED = "unexplained"


REASONS: tuple[Reason, ...] = tuple(Reason)


@dataclass(frozen=True)
class Threshold:
    """The agreed threshold: a flag needs a move bigger than both limits.

    ``percent`` is the share of last run's net pay. ``minimum_amount`` is a floor in
    pounds, so a 20% move on a tiny payment is not flagged. Both limits are strict:
    a movement exactly at the threshold is not flagged. An employee with no net pay
    last run has no percentage, so only the minimum amount applies to them.
    """

    percent: Decimal = DEFAULT_THRESHOLD_PERCENT
    minimum_amount: Decimal = ZERO

    def __post_init__(self) -> None:
        for name in ("percent", "minimum_amount"):
            value = getattr(self, name)
            if isinstance(value, float):
                raise AnomalyError(f"threshold {name} must not be constructed from a float")
            try:
                amount = value if isinstance(value, Decimal) else Decimal(str(value))
            except Exception as exc:
                raise AnomalyError(f"threshold {name} is not a number: {value!r}") from exc
            if not amount.is_finite() or amount < ZERO:
                raise AnomalyError(f"threshold {name} must be zero or more: {value!r}")
            object.__setattr__(self, name, amount)


def _text(name: str, value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise AnomalyError(f"{name} must be a non-empty string")
    return value.strip()


@dataclass(frozen=True)
class NetPayLine:
    """An employee's net pay in a pay run."""

    employee_id: str
    net_pay: Decimal

    def __post_init__(self) -> None:
        object.__setattr__(self, "employee_id", _text("employee_id", self.employee_id))
        try:
            object.__setattr__(self, "net_pay", money(self.net_pay))
        except ValueError as exc:
            raise AnomalyError(f"employee {self.employee_id}: {exc}") from exc


@dataclass(frozen=True)
class EmployeeFacts:
    """What is known about an employee that can explain a movement."""

    employee_id: str
    start_date: date | None = None
    leaving_date: date | None = None
    rate_change_date: date | None = None


@dataclass(frozen=True)
class RunNet:
    """One pay run: its period and the net pay of each employee in it."""

    run_id: str
    period_start: date
    period_end: date
    lines: tuple[NetPayLine, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "run_id", _text("run_id", self.run_id))
        if self.period_end < self.period_start:
            raise AnomalyError(f"run {self.run_id} ends before it starts")
        ids = [line.employee_id for line in self.lines]
        if len(set(ids)) != len(ids):
            raise AnomalyError(f"run {self.run_id} lists an employee more than once")
        object.__setattr__(self, "lines", tuple(sorted(self.lines, key=lambda x: x.employee_id)))

    @property
    def total(self) -> Decimal:
        return sum((line.net_pay for line in self.lines), ZERO)

    def net_by_employee(self) -> dict[str, Decimal]:
        return {line.employee_id: line.net_pay for line in self.lines}


@dataclass(frozen=True)
class Movement:
    """How one employee's net pay moved between two runs."""

    employee_id: str
    previous_net: Decimal
    current_net: Decimal
    in_previous: bool
    in_current: bool

    @property
    def amount(self) -> Decimal:
        return self.current_net - self.previous_net

    @property
    def percent(self) -> Decimal | None:
        """The move as a share of last run's net pay, or ``None`` if that was nothing."""
        if not self.previous_net:
            return None
        return (self.amount * HUNDRED / self.previous_net).quantize(
            PERCENT_PLACES, rounding=ROUND_HALF_UP
        )


def movements_between(previous: RunNet, current: RunNet) -> list[Movement]:
    """Every employee in either run. Someone missing from a run has net pay of zero in it."""
    before, after = previous.net_by_employee(), current.net_by_employee()
    return [
        Movement(
            employee_id=employee,
            previous_net=before.get(employee, ZERO),
            current_net=after.get(employee, ZERO),
            in_previous=employee in before,
            in_current=employee in after,
        )
        for employee in sorted(before.keys() | after.keys())
    ]


def is_flagged(movement: Movement, threshold: Threshold) -> bool:
    """Whether a movement is bigger than the agreed threshold. Exactly at it is not."""
    size = abs(movement.amount)
    if size <= threshold.minimum_amount:
        return False
    percent = movement.percent
    if percent is None:
        return size > ZERO
    return abs(percent) > threshold.percent


def _within(day: date | None, after: date, up_to: date) -> bool:
    """Whether ``day`` falls after ``after`` and on or before ``up_to``."""
    return day is not None and after < day <= up_to


def classify(
    movement: Movement, facts: EmployeeFacts | None, previous: RunNet, current: RunNet
) -> Reason:
    """The reason for a movement, trying new starter, leaver, rate change in that order.

    The dates must fall in the current run's period, that is after the previous run's
    period ended and on or before this one ends. A date outside it explains nothing,
    so a starter who should have been paid a run ago, or someone paid after leaving, is
    left as unexplained for a person to look at.
    """
    if facts is not None:
        after, up_to = previous.period_end, current.period_end
        if not movement.in_previous and movement.in_current and _within(
            facts.start_date, after, up_to
        ):
            return Reason.NEW_STARTER
        if _within(facts.leaving_date, after, up_to):
            return Reason.LEAVER
        if movement.in_previous and movement.in_current and _within(
            facts.rate_change_date, after, up_to
        ):
            return Reason.RATE_CHANGE
    return Reason.UNEXPLAINED


@dataclass(frozen=True)
class FlaggedMovement:
    run_id: str
    movement: Movement
    reason: Reason


@dataclass(frozen=True)
class ReasonTotals:
    reason: Reason
    employees: int
    total_movement: Decimal
    total_absolute: Decimal


@dataclass(frozen=True)
class RunAnomalyReport:
    """The flagged movements for one run, with counts and values by reason."""

    run_id: str
    previous_run_id: str | None
    threshold: Threshold
    employees_compared: int
    flagged: tuple[FlaggedMovement, ...]
    by_reason: tuple[ReasonTotals, ...]
    total_movement: Decimal

    @property
    def flagged_employees(self) -> int:
        return len(self.flagged)

    @property
    def flagged_value(self) -> Decimal:
        return sum((f.movement.amount for f in self.flagged), ZERO)

    @property
    def flagged_absolute(self) -> Decimal:
        return sum((abs(f.movement.amount) for f in self.flagged), ZERO)


def build_run_report(
    previous: RunNet,
    current: RunNet,
    facts: Iterable[EmployeeFacts] = (),
    threshold: Threshold | None = None,
) -> RunAnomalyReport:
    """Flag the movements in ``current`` against ``previous`` and give each a reason.

    The report ties out before it is returned: every employee's movement, flagged or
    not, adds up to the change in the run's net pay. If it does not, the report is
    refused, because a list of anomalies that does not reconcile cannot be trusted.
    """
    threshold = threshold or Threshold()
    known = {f.employee_id: f for f in facts}
    moves = movements_between(previous, current)
    if sum((m.amount for m in moves), ZERO) != current.total - previous.total:
        raise AnomalyTieOutError(
            f"{CHECK_CODE} run {current.run_id}: movements add up to "
            f"{sum((m.amount for m in moves), ZERO)} but net pay changed by "
            f"{current.total - previous.total}"
        )
    flagged = tuple(
        FlaggedMovement(current.run_id, m, classify(m, known.get(m.employee_id), previous, current))
        for m in moves
        if is_flagged(m, threshold)
    )
    by_reason = tuple(
        ReasonTotals(
            reason,
            sum(1 for f in flagged if f.reason == reason),
            sum((f.movement.amount for f in flagged if f.reason == reason), ZERO),
            sum((abs(f.movement.amount) for f in flagged if f.reason == reason), ZERO),
        )
        for reason in REASONS
    )
    return RunAnomalyReport(
        current.run_id, previous.run_id, threshold, len(moves), flagged, by_reason,
        sum((m.amount for m in moves), ZERO),
    )
