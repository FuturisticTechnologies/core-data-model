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
