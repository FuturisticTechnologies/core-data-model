"""Before and after check for pay run totals on a reference data change (SNOV-461).

After a reference data change (a PAYE rate, an NI threshold, a statutory limit) a sample
of closed pay runs is run again. The gross, tax, NI and statutory totals from the re-run
are compared with the totals stored when the run was closed. Any difference is recorded
with the reference row that caused it.

Pure functions over plain values. The re-run itself is supplied by the caller as a
function, so the comparison and the attribution can be checked without a database.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from app.core.pay_run_ni_totals import PayRunTotalsError, money
from app.core.reference_change_log import CHANGED, INTRODUCED, Change
from app.core.report_export import csv_bytes, fixed

#: The totals that are compared, in the order they are reported.
MEASURES: tuple[str, ...] = ("gross", "tax", "employee_ni", "employer_ni", "statutory")

CHECK_CODE = "REG-RUN-01"


class RegressionError(ValueError):
    """Bad input to the before and after check."""


def _text(name: str, value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise RegressionError(f"{name} must be a non-empty string")
    return value.strip()


def totals(source: Mapping[str, Any], label: str) -> dict[str, Decimal]:
    """All five totals as money. A missing measure or a float is refused, not read as zero."""
    result: dict[str, Decimal] = {}
    for measure in MEASURES:
        if measure not in source:
            raise RegressionError(f"{label}: no {measure} total")
        try:
            result[measure] = money(source[measure])
        except PayRunTotalsError as exc:
            raise RegressionError(f"{label}: {measure}: {exc}") from exc
    return result


@dataclass(frozen=True)
class ClosedRun:
    """A closed pay run with the totals stored when it was closed."""

    run_id: str
    pay_date: date
    stored: Mapping[str, Decimal]

    def __post_init__(self) -> None:
        object.__setattr__(self, "run_id", _text("run_id", self.run_id))
        object.__setattr__(self, "stored", totals(self.stored, f"run {self.run_id}"))


def sample_runs(runs: Iterable[ClosedRun], size: int) -> list[ClosedRun]:
    """A repeatable sample of closed runs, spread across the pay dates.

    Runs are ordered by pay date then id and picked at even steps, always including the
    first and the last, so the same runs are checked every time and the sample covers
    the whole period rather than only the latest runs. A run listed twice is refused.
    """
    ordered = sorted(runs, key=lambda r: (r.pay_date, r.run_id))
    ids = [r.run_id for r in ordered]
    if len(set(ids)) != len(ids):
        raise RegressionError("a pay run is listed more than once")
    if size < 1:
        raise RegressionError("the sample must have at least one run")
    if size >= len(ordered):
        return ordered
    if size == 1:
        return ordered[:1]
    last = len(ordered) - 1
    return [ordered[round(i * last / (size - 1))] for i in range(size)]


#: The totals each reference dataset can move. A statutory limit changes who is paid.
DATASET_MEASURES: dict[str, tuple[str, ...]] = {
    "paye": ("tax",),
    "ni": ("employee_ni", "employer_ni"),
    "statutory": ("statutory",),
}


def reference_changes(changes: Iterable[Change]) -> list[Change]:
    """The rows that can change a run: new rates and rates whose value changed.

    A rollover into a new period with the same value (``unchanged``) cannot move a total.
    """
    return [c for c in changes if c.change_type in (INTRODUCED, CHANGED)]


def measures_for(
    change: Change, code_measures: Mapping[str, tuple[str, ...]] | None = None
) -> tuple[str, ...]:
    """The totals a reference row can move: its code if the caller says, else its dataset."""
    if code_measures and change.code in code_measures:
        return code_measures[change.code]
    try:
        return DATASET_MEASURES[change.dataset]
    except KeyError as exc:
        raise RegressionError(f"no totals are known for dataset {change.dataset!r}") from exc


@dataclass(frozen=True)
class Difference:
    """One total from the re-run that is not what was stored."""

    run_id: str
    pay_date: date
    measure: str
    stored: Decimal
    rerun: Decimal

    @property
    def difference(self) -> Decimal:
        return self.rerun - self.stored


NO_CHANGE = "no_reference_change_in_force"
RUN_BEFORE_CHANGE = "run_before_the_change"
REFERENCE_CHANGE = "reference_change"


def compare_run(run: ClosedRun, rerun: Mapping[str, Any]) -> list[Difference]:
    """The totals that differ between the stored result and the re-run, to the penny."""
    again = totals(rerun, f"re-run of {run.run_id}")
    return [
        Difference(run.run_id, run.pay_date, m, run.stored[m], again[m])
        for m in MEASURES
        if run.stored[m] != again[m]
    ]


def candidates(
    diff: Difference,
    changes: Iterable[Change],
    code_measures: Mapping[str, tuple[str, ...]] | None = None,
) -> list[Change]:
    """The reference rows that were in force on the run's pay date and can move this total."""
    return [
        c for c in reference_changes(changes)
        if diff.measure in measures_for(c, code_measures)
        and c.effective_from <= diff.pay_date
        and (c.effective_to is None or diff.pay_date <= c.effective_to)
    ]


def cause_for(
    diff: Difference,
    changes: Iterable[Change],
    code_measures: Mapping[str, tuple[str, ...]] | None = None,
) -> tuple[str, list[Change]]:
    """Why a total moved, and the reference rows that could have moved it.

    ``reference_change``: a changed row was in force on the pay date, so the difference
    is expected and the row is named. ``run_before_the_change``: only rows that start
    after the pay date could move this total, so they cannot explain it. The last cause,
    ``no_reference_change_in_force``, means nothing could. The last two are defects to
    be looked at.
    """
    changes = list(changes)
    found = candidates(diff, changes, code_measures)
    if found:
        return REFERENCE_CHANGE, found
    later = [
        c for c in reference_changes(changes)
        if diff.measure in measures_for(c, code_measures) and c.effective_from > diff.pay_date
    ]
    return (RUN_BEFORE_CHANGE if later else NO_CHANGE), []


@dataclass(frozen=True)
class Explained:
    """A difference with its cause and the reference rows named for it."""

    difference: Difference
    cause: str
    rows: tuple[Change, ...]

    @property
    def expected(self) -> bool:
        return self.cause == REFERENCE_CHANGE


@dataclass(frozen=True)
class RegressionResult:
    runs_checked: tuple[str, ...]
    explained: tuple[Explained, ...]

    @property
    def runs_with_differences(self) -> list[str]:
        return sorted({e.difference.run_id for e in self.explained})

    @property
    def defects(self) -> tuple[Explained, ...]:
        return tuple(e for e in self.explained if not e.expected)

    def count(self, measure: str) -> int:
        return sum(1 for e in self.explained if e.difference.measure == measure)


def check_regression(
    runs: Iterable[ClosedRun],
    rerun: Callable[[ClosedRun], Mapping[str, Any]],
    changes: Iterable[Change],
    sample_size: int,
    code_measures: Mapping[str, tuple[str, ...]] | None = None,
) -> RegressionResult:
    """Re-run a sample of closed runs and explain every total that moved.

    ``rerun`` takes a closed run and returns the five totals as now calculated, using the
    reference data as it is after the change.
    """
    changes = list(changes)
    sample = sample_runs(runs, sample_size)
    explained: list[Explained] = []
    for run in sample:
        for diff in compare_run(run, rerun(run)):
            cause, rows = cause_for(diff, changes, code_measures)
            explained.append(Explained(diff, cause, tuple(rows)))
    return RegressionResult(tuple(r.run_id for r in sample), tuple(explained))


COLUMNS: tuple[str, ...] = (
    "run_id", "pay_date", "measure", "stored", "rerun", "difference", "cause", "reference_rows",
)


def _row_label(change: Change) -> str:
    qualifier = f" {change.qualifier}" if change.qualifier else ""
    return f"{change.dataset} {change.code}{qualifier} from {change.effective_from.isoformat()}"


def regression_rows(result: RegressionResult) -> list[dict[str, str]]:
    """One row per total that moved, by run then measure. Empty when every run matched."""
    order = {m: i for i, m in enumerate(MEASURES)}
    ordered = sorted(
        result.explained, key=lambda e: (e.difference.run_id, order[e.difference.measure])
    )
    return [
        {
            "run_id": e.difference.run_id,
            "pay_date": e.difference.pay_date.isoformat(),
            "measure": e.difference.measure,
            "stored": fixed(e.difference.stored),
            "rerun": fixed(e.difference.rerun),
            "difference": fixed(e.difference.difference),
            "cause": e.cause,
            "reference_rows": "; ".join(_row_label(c) for c in e.rows),
        }
        for e in ordered
    ]


def regression_csv(result: RegressionResult) -> bytes:
    """The differences in the shared finance CSV format (UTF-8 with BOM, every field quoted)."""
    return csv_bytes(COLUMNS, regression_rows(result))


__all__ = [
    "CHECK_CODE",
    "COLUMNS",
    "DATASET_MEASURES",
    "MEASURES",
    "NO_CHANGE",
    "REFERENCE_CHANGE",
    "RUN_BEFORE_CHANGE",
    "ClosedRun",
    "Difference",
    "Explained",
    "RegressionError",
    "RegressionResult",
    "candidates",
    "cause_for",
    "check_regression",
    "compare_run",
    "measures_for",
    "reference_changes",
    "regression_csv",
    "regression_rows",
    "sample_runs",
    "totals",
]
