"""Month-on-month payroll variance analysis (SNOV-445).

Before a pay run is approved, payroll wants to know which employees were paid
unusually compared with their recent pay. For each employee the report sets the
current run's gross pay, total deductions and net pay against the average of that
employee's previous three comparable runs, and shows the movement as an amount
and a percentage.

Rules the tests pin down:

* *Comparable* runs are runs with the same pay frequency that ended before the
  current run. An employee's baseline is the average over the latest three of
  those runs in which the employee was paid.
* An employee with fewer than three such runs is shown as ``not_comparable``,
  with the reason, instead of being dropped. They still count in the run totals.
* A measure is flagged when its movement reaches the threshold percentage. The
  threshold is a parameter; the default is ``DEFAULT_THRESHOLD_PERCENT``.
* Likely causes are reported only where the inputs show them: a statutory payment
  starting or stopping, a tax code change, or a new starter. A flagged line with
  no known cause has an empty cause list; the report never invents one.
* The report is read-only over the stored run totals. Its current totals must tie
  to the stored pay run totals to the penny, or it refuses to build.

This module holds pure functions over plain values, so the rules are testable
without a database. Money handling is shared with ``app.core.pay_run_ni_totals``:
two places, ROUND_HALF_UP, and floats refused.
"""
from __future__ import annotations

import csv
import io
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum
from typing import Any

from app.core.pay_run_ni_totals import PENNY, ZERO, PayRunTotalsError, money

#: Number of previous comparable runs the baseline is averaged over.
BASELINE_RUNS = 3

#: Movement, in percent, at which a measure is flagged unless the caller says otherwise.
DEFAULT_THRESHOLD_PERCENT = Decimal("10.00")

#: Check code quoted in tie-out errors, so a failure can be found in the logs.
CHECK_CODE = "PR-VAR-01"

HUNDRED = Decimal(100)


class VarianceError(ValueError):
    """An input to the variance report is not valid."""


class VarianceTieOutError(VarianceError):
    """The report's current totals do not tie to the stored pay run totals."""


class Measure(StrEnum):
    """The three figures compared for every employee."""

    GROSS = "gross_pay"
    DEDUCTIONS = "total_deductions"
    NET = "net_pay"


MEASURES: tuple[Measure, ...] = (Measure.GROSS, Measure.DEDUCTIONS, Measure.NET)


class Status(StrEnum):
    COMPARABLE = "comparable"
    NOT_COMPARABLE = "not_comparable"


class Cause(StrEnum):
    """Likely reasons for a movement, reported only where the inputs show them."""

    STATUTORY_PAYMENT = "statutory_payment"
    TAX_CODE_CHANGE = "tax_code_change"
    NEW_STARTER = "new_starter"


def _require_text(name: str, value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise VarianceError(f"{name} must be a non-empty string")
    return value.strip()


def _require_money(name: str, value: Any) -> Decimal:
    if value is None or value == "":
        raise VarianceError(f"{name} is missing")
    try:
        return money(value)
    except PayRunTotalsError as exc:
        raise VarianceError(f"{name}: {exc}") from exc


@dataclass(frozen=True)
class RunLine:
    """One employee's stored figures in one pay run."""

    run_id: str
    employee_number: str
    gross_pay: Decimal
    total_deductions: Decimal
    net_pay: Decimal
    tax_code: str
    statutory_pay: Decimal = ZERO
    new_starter: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "run_id", _require_text("run_id", self.run_id))
        employee = _require_text("employee_number", self.employee_number)
        object.__setattr__(self, "employee_number", employee)
        object.__setattr__(self, "tax_code", _require_text("tax_code", self.tax_code).upper())
        for name in ("gross_pay", "total_deductions", "net_pay", "statutory_pay"):
            value = _require_money(f"{employee} {name}", getattr(self, name))
            object.__setattr__(self, name, value)
        if self.gross_pay - self.total_deductions != self.net_pay:
            raise VarianceError(
                f"{employee} in run {self.run_id}: gross {self.gross_pay} less deductions "
                f"{self.total_deductions} is not net {self.net_pay}"
            )


@dataclass(frozen=True)
class PayRun:
    """A pay run's lines, with the facts needed to decide which runs are comparable."""

    run_id: str
    pay_frequency: str
    period_end: date
    lines: tuple[RunLine, ...]
    _index: dict[str, RunLine] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "run_id", _require_text("run_id", self.run_id))
        frequency = _require_text("pay_frequency", self.pay_frequency).lower()
        object.__setattr__(self, "pay_frequency", frequency)
        if not isinstance(self.period_end, date):
            raise VarianceError(f"run {self.run_id} has no period end date")
        lines = tuple(self.lines)
        index: dict[str, RunLine] = {}
        for line in lines:
            if line.run_id != self.run_id:
                raise VarianceError(
                    f"line for {line.employee_number} belongs to run {line.run_id}, "
                    f"not {self.run_id}"
                )
            if line.employee_number in index:
                raise VarianceError(
                    f"{line.employee_number} appears twice in run {self.run_id}"
                )
            index[line.employee_number] = line
        object.__setattr__(self, "lines", lines)
        object.__setattr__(self, "_index", index)

    def line_for(self, employee_number: str) -> RunLine | None:
        return self._index.get(employee_number)

    def total(self, measure: Measure) -> Decimal:
        return money(sum((getattr(line, measure.value) for line in self.lines), ZERO))


def comparable_history(current: PayRun, history: Iterable[PayRun]) -> list[PayRun]:
    """Earlier runs on the same pay frequency as ``current``, newest first.

    The current run itself, runs on another frequency, and runs that ended on or
    after the current run's period end are left out. A run id given twice is an
    error, because it would be averaged twice.
    """
    runs: dict[str, PayRun] = {}
    for run in history:
        if run.run_id == current.run_id:
            continue
        if run.pay_frequency != current.pay_frequency:
            continue
        if run.period_end >= current.period_end:
            continue
        if run.run_id in runs:
            raise VarianceError(f"run {run.run_id} appears twice in the history")
        runs[run.run_id] = run
    return sorted(runs.values(), key=lambda run: run.period_end, reverse=True)


def employee_baseline(
    employee_number: str,
    comparable_runs: Sequence[PayRun],
    count: int = BASELINE_RUNS,
) -> list[RunLine]:
    """The employee's lines from their latest ``count`` comparable runs, newest first.

    ``comparable_runs`` must be newest first, as ``comparable_history`` returns it.
    The list is shorter than ``count`` when the employee has fewer prior runs.
    """
    lines: list[RunLine] = []
    for run in comparable_runs:
        line = run.line_for(employee_number)
        if line is None:
            continue
        lines.append(line)
        if len(lines) == count:
            break
    return lines


@dataclass(frozen=True)
class MeasureVariance:
    """One measure for one employee: current, baseline and the movement between them."""

    measure: Measure
    current: Decimal
    baseline: Decimal | None
    amount: Decimal | None
    percent: Decimal | None
    flagged: bool


def require_threshold(value: Any) -> Decimal:
    """Validate a flagging threshold: a non-negative percentage, never a float."""
    if isinstance(value, float):
        raise VarianceError("threshold must not be constructed from a float")
    try:
        threshold = value if isinstance(value, Decimal) else Decimal(str(value))
    except Exception as exc:
        raise VarianceError(f"not a threshold: {value!r}") from exc
    if not threshold.is_finite() or threshold < ZERO:
        raise VarianceError(f"threshold must be a finite, non-negative percentage: {value!r}")
    return threshold


def variance_percent(amount: Decimal, baseline: Decimal) -> Decimal | None:
    """Movement as a percentage of the baseline, or ``None`` when the baseline is zero."""
    if baseline == ZERO:
        return None
    return (amount / abs(baseline) * HUNDRED).quantize(PENNY, rounding=ROUND_HALF_UP)


def is_flagged(amount: Decimal, percent: Decimal | None, threshold: Decimal) -> bool:
    """A movement is flagged when it exceeds the threshold.

    With a zero baseline there is no percentage to compare, so any non-zero amount
    is flagged: pay that appears from nothing is exactly what payroll wants to see.
    """
    if percent is None:
        return amount != ZERO
    return abs(percent) > threshold


def measure_variance(
    measure: Measure,
    current: RunLine,
    baseline_lines: Sequence[RunLine],
    threshold_percent: Decimal,
) -> MeasureVariance:
    """Compare one measure of the current line with the average of its baseline lines."""
    if not baseline_lines:
        raise VarianceError(f"{current.employee_number} has no baseline for {measure}")
    values = [getattr(line, measure.value) for line in baseline_lines]
    baseline = money(sum(values, ZERO) / len(values))
    value = getattr(current, measure.value)
    amount = value - baseline
    percent = variance_percent(amount, baseline)
    return MeasureVariance(
        measure=measure,
        current=value,
        baseline=baseline,
        amount=amount,
        percent=percent,
        flagged=is_flagged(amount, percent, threshold_percent),
    )


def likely_causes(current: RunLine, baseline_lines: Sequence[RunLine]) -> tuple[Cause, ...]:
    """Causes the inputs show for a movement, in a fixed order.

    ``baseline_lines`` is newest first. A statutory payment counts as a cause when
    it started or stopped: paid now and never in the baseline, or the reverse. A tax
    code change is compared with the employee's most recent baseline line.
    """
    causes: list[Cause] = []
    if baseline_lines:
        had_statutory = any(line.statutory_pay > ZERO for line in baseline_lines)
        if (current.statutory_pay > ZERO) != had_statutory:
            causes.append(Cause.STATUTORY_PAYMENT)
        if current.tax_code != baseline_lines[0].tax_code:
            causes.append(Cause.TAX_CODE_CHANGE)
    if current.new_starter:
        causes.append(Cause.NEW_STARTER)
    return tuple(causes)


@dataclass(frozen=True)
class EmployeeVariance:
    """One employee's row in the report."""

    employee_number: str
    status: Status
    prior_runs: int
    measures: tuple[MeasureVariance, ...]
    causes: tuple[Cause, ...]
    reason: str

    @property
    def flagged(self) -> bool:
        return any(m.flagged for m in self.measures)

    def measure(self, measure: Measure) -> MeasureVariance:
        for item in self.measures:
            if item.measure is measure:
                return item
        raise KeyError(f"no variance for {measure}")


def employee_variance(
    current: RunLine,
    baseline_lines: Sequence[RunLine],
    threshold_percent: Decimal,
) -> EmployeeVariance:
    """Build the report row for one employee.

    With fewer than ``BASELINE_RUNS`` prior runs the row is ``not_comparable``: the
    current figures are kept and the reason says how many runs were found.
    """
    causes = likely_causes(current, baseline_lines)
    prior = len(baseline_lines)
    if prior < BASELINE_RUNS:
        measures = tuple(
            MeasureVariance(m, getattr(current, m.value), None, None, None, False)
            for m in MEASURES
        )
        return EmployeeVariance(
            employee_number=current.employee_number,
            status=Status.NOT_COMPARABLE,
            prior_runs=prior,
            measures=measures,
            causes=causes,
            reason=f"{prior} prior comparable run(s); {BASELINE_RUNS} needed",
        )
    measures = tuple(
        measure_variance(m, current, baseline_lines, threshold_percent) for m in MEASURES
    )
    return EmployeeVariance(
        employee_number=current.employee_number,
        status=Status.COMPARABLE,
        prior_runs=prior,
        measures=measures,
        causes=causes,
        reason="",
    )
