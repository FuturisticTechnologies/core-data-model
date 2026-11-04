"""Payroll evidence export for reconciliation and audit (SNOV-449).

An employer exports payroll evidence in a form finance and auditors can reconcile
against the general ledger. The export follows the grain and control-row rules of
the pay run reconciliation export (SNOV-363, ``docs/handbook/reconciliation-export.md``):

* **One row per employee per pay run**, then one **control row** for the run. The
  control row carries the sum of the employee rows next to the totals stored on
  the pay run, and ``tie_back`` is ``PASS`` only when every pair agrees.
* **No file is emitted if a pair disagrees.** The caller gets an error naming each
  disagreeing column and both values. An inconsistent reconciliation file is
  worse than none: someone reconciles against it and the gap is blamed on the ledger.
* The first twenty columns are exactly those of the SNOV-363 specification, in the
  same order. This export adds columns after them and never reorders them.

On top of that grain it adds what an auditor asks next:

* the **tax code**, **NI category** and **NI thresholds** applied to each employee,
  each with its **source**, so a figure can be traced to why it was used;
* **statutory payment** and **pension** columns, which stay empty until M8 and M9
  data is available. For one run they are all or nothing: a column given for some
  employees and not others is refused, because its control sum would mislead;
* **who produced the export and when**, on every row, and as an export record.

The export is tenant-scoped, and a re-run for the same period **replaces** the
earlier export; it never adds a second one (``register_export``).

This module holds pure functions over plain values, so the rules are testable
without a database. Money handling is shared with ``app.core.pay_run_ni_totals``.
"""
from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from app.core.ni_reference import CATEGORIES
from app.core.pay_run_ni_totals import ZERO, PayRunTotalsError, money
from app.core.report_export import csv_bytes, fixed
from app.core.tax_code_history import SOURCES as TAX_CODE_SOURCES
from app.core.tax_code_history import TAX_CODE_PATTERN

#: Check code quoted in tie-back errors, so a failure can be found in the logs.
CHECK_TIE_BACK = "EVD-01"

#: Columns that are empty until the M8 (statutory) and M9 (pension) data exists.
OPTIONAL_FIELDS: tuple[str, ...] = ("statutory_pay", "employee_pension", "employer_pension")

HASH_PATTERN = re.compile(r"^[0-9a-f]{64}$")


class EvidenceError(ValueError):
    """An input to the evidence export is not valid."""


class TenantScopeError(EvidenceError):
    """A pay run belongs to a different employer from the one exporting."""


class EvidenceTieBackError(EvidenceError):
    """A control row's sums do not agree with the totals stored on the pay run."""


def _text(name: str, value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise EvidenceError(f"{name} must be a non-empty string")
    return value.strip()


def _amount(name: str, value: Any, *, positive: bool = False) -> Decimal:
    if value is None or value == "":
        raise EvidenceError(f"{name} is missing")
    try:
        amount = money(value)
    except PayRunTotalsError as exc:
        raise EvidenceError(f"{name}: {exc}") from exc
    if amount < ZERO or (positive and amount == ZERO):
        kind = "positive" if positive else "not negative"
        raise EvidenceError(f"{name} must be {kind}: {amount}")
    return amount


def _date(name: str, value: Any) -> date:
    if not isinstance(value, date) or isinstance(value, datetime):
        raise EvidenceError(f"{name} must be a date")
    return value


@dataclass(frozen=True)
class EvidenceLine:
    """One employee's stored figures in one pay run, with the evidence behind them."""

    pay_run_id: str
    employee_number: str
    employee_name: str
    gross_pay: Decimal
    total_deductions: Decimal
    net_pay: Decimal
    employer_ni: Decimal
    tax_code: str
    tax_code_source: str
    ni_category: str
    ni_category_source: str
    ni_primary_threshold: Decimal
    ni_secondary_threshold: Decimal
    ni_upper_earnings_limit: Decimal
    ni_thresholds_source: str
    currency: str = "GBP"
    tax_code_source_reference: str | None = None
    statutory_pay: Decimal | None = None
    employee_pension: Decimal | None = None
    employer_pension: Decimal | None = None

    def __post_init__(self) -> None:
        for name in (
            "pay_run_id",
            "employee_number",
            "employee_name",
            "ni_category_source",
            "ni_thresholds_source",
            "currency",
        ):
            object.__setattr__(self, name, _text(name, getattr(self, name)))
        who = self.employee_number
        code = _text("tax_code", self.tax_code).upper()
        if not TAX_CODE_PATTERN.match(code):
            raise EvidenceError(f"{who}: {code!r} is not a valid tax code")
        object.__setattr__(self, "tax_code", code)
        if self.tax_code_source not in TAX_CODE_SOURCES:
            raise EvidenceError(
                f"{who}: tax code source must be one of {', '.join(TAX_CODE_SOURCES)}, "
                f"got {self.tax_code_source!r}"
            )
        category = _text("ni_category", self.ni_category).upper()
        if category not in CATEGORIES:
            raise EvidenceError(f"{who}: {category!r} is not an NI category")
        object.__setattr__(self, "ni_category", category)
        for name in ("gross_pay", "total_deductions", "net_pay", "employer_ni"):
            object.__setattr__(self, name, _amount(f"{who} {name}", getattr(self, name)))
        for name in ("ni_primary_threshold", "ni_secondary_threshold", "ni_upper_earnings_limit"):
            value = _amount(f"{who} {name}", getattr(self, name), positive=True)
            object.__setattr__(self, name, value)
        for name in OPTIONAL_FIELDS:
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, _amount(f"{who} {name}", value))
        if self.gross_pay - self.total_deductions != self.net_pay:
            raise EvidenceError(
                f"{who} in run {self.pay_run_id}: gross {self.gross_pay} less deductions "
                f"{self.total_deductions} is not net {self.net_pay}"
            )


@dataclass(frozen=True)
class RunHeader:
    """The pay run's identity and the totals stored on it."""

    tenant_id: str
    pay_run_id: str
    period_start: date
    period_end: date
    payment_date: date
    calculation_version: str
    ledger_entry_hash: str
    stored_gross_pay: Decimal
    stored_total_deductions: Decimal
    stored_net_pay: Decimal
    stored_employer_ni: Decimal
    stored_employee_count: int

    def __post_init__(self) -> None:
        for name in ("tenant_id", "pay_run_id", "calculation_version"):
            object.__setattr__(self, name, _text(name, getattr(self, name)))
        for name in ("period_start", "period_end", "payment_date"):
            _date(name, getattr(self, name))
        if self.period_end < self.period_start:
            raise EvidenceError(f"run {self.pay_run_id} ends before it starts")
        if not isinstance(self.ledger_entry_hash, str) or not HASH_PATTERN.match(
            self.ledger_entry_hash
        ):
            raise EvidenceError(f"run {self.pay_run_id}: ledger_entry_hash must be 64 hex digits")
        for name in (
            "stored_gross_pay",
            "stored_total_deductions",
            "stored_net_pay",
            "stored_employer_ni",
        ):
            label = f"run {self.pay_run_id} {name}"
            object.__setattr__(self, name, _amount(label, getattr(self, name)))
        count = self.stored_employee_count
        if isinstance(count, bool) or not isinstance(count, int) or count < 0:
            raise EvidenceError(f"run {self.pay_run_id}: stored_employee_count must be a count")


@dataclass(frozen=True)
class RunEvidence:
    """A pay run's header and its employee lines."""

    header: RunHeader
    lines: tuple[EvidenceLine, ...]

    def __post_init__(self) -> None:
        lines = tuple(self.lines)
        run_id = self.header.pay_run_id
        seen: set[str] = set()
        for line in lines:
            if line.pay_run_id != run_id:
                raise EvidenceError(
                    f"line for {line.employee_number} belongs to run {line.pay_run_id}, "
                    f"not {run_id}"
                )
            if line.employee_number in seen:
                raise EvidenceError(f"{line.employee_number} appears twice in run {run_id}")
            seen.add(line.employee_number)
        if len({line.currency for line in lines}) > 1:
            raise EvidenceError(f"run {run_id} mixes currencies")
        for name in OPTIONAL_FIELDS:
            given = [getattr(line, name) is not None for line in lines]
            if any(given) and not all(given):
                raise EvidenceError(
                    f"{name} is given for some employees in run {run_id} but not all"
                )
        ordered = sorted(lines, key=lambda item: item.employee_number)
        object.__setattr__(self, "lines", tuple(ordered))

    def has(self, name: str) -> bool:
        """Whether an optional column is available for this run (given for every line)."""
        return bool(self.lines) and all(getattr(line, name) is not None for line in self.lines)

    @property
    def currency(self) -> str:
        return self.lines[0].currency if self.lines else "GBP"


@dataclass(frozen=True)
class Control:
    """The control row's figures: sums of the employee rows, from the lines."""

    gross_pay: Decimal
    total_deductions: Decimal
    net_pay: Decimal
    employer_ni: Decimal
    employee_count: int
    statutory_pay: Decimal | None
    employee_pension: Decimal | None
    employer_pension: Decimal | None


def _sum(run: RunEvidence, name: str) -> Decimal:
    return money(sum((getattr(line, name) for line in run.lines), ZERO))


def control_for(run: RunEvidence) -> Control:
    """Sum the employee rows. An optional column is summed only if it is available."""
    return Control(
        gross_pay=_sum(run, "gross_pay"),
        total_deductions=_sum(run, "total_deductions"),
        net_pay=_sum(run, "net_pay"),
        employer_ni=_sum(run, "employer_ni"),
        employee_count=len(run.lines),
        statutory_pay=_sum(run, "statutory_pay") if run.has("statutory_pay") else None,
        employee_pension=_sum(run, "employee_pension") if run.has("employee_pension") else None,
        employer_pension=_sum(run, "employer_pension") if run.has("employer_pension") else None,
    )


def tie_back(run: RunEvidence) -> Control:
    """Return the control figures, or raise if any sum disagrees with its stored total.

    Every pair is checked and every disagreement is named in the error, so the
    cause is found in one pass.
    """
    control = control_for(run)
    header = run.header
    pairs = (
        ("gross_pay", control.gross_pay, "stored_gross_pay", header.stored_gross_pay),
        (
            "total_deductions",
            control.total_deductions,
            "stored_total_deductions",
            header.stored_total_deductions,
        ),
        ("net_pay", control.net_pay, "stored_net_pay", header.stored_net_pay),
        ("employer_ni", control.employer_ni, "stored_employer_ni", header.stored_employer_ni),
        (
            "employee_count",
            control.employee_count,
            "stored_employee_count",
            header.stored_employee_count,
        ),
    )
    problems = [
        f"{CHECK_TIE_BACK} run {header.pay_run_id}: {name} {summed} vs {stored_name} {stored}"
        for name, summed, stored_name, stored in pairs
        if summed != stored
    ]
    if problems:
        raise EvidenceTieBackError("; ".join(problems))
    return control


#: The first twenty columns are those of the SNOV-363 specification, in order.
#: Everything after ``ledger_entry_hash`` is added by this export.
EXPORT_COLUMNS: tuple[str, ...] = (
    "row_type",
    "pay_run_id",
    "period_start",
    "period_end",
    "payment_date",
    "employee_number",
    "employee_name",
    "gross_pay",
    "total_deductions",
    "net_pay",
    "employer_ni",
    "employee_count",
    "stored_gross_pay",
    "stored_total_deductions",
    "stored_net_pay",
    "stored_employee_count",
    "tie_back",
    "currency",
    "calculation_version",
    "ledger_entry_hash",
    "stored_employer_ni",
    "tax_code",
    "tax_code_source",
    "tax_code_source_reference",
    "ni_category",
    "ni_category_source",
    "ni_primary_threshold",
    "ni_secondary_threshold",
    "ni_upper_earnings_limit",
    "ni_thresholds_source",
    "statutory_pay",
    "employee_pension",
    "employer_pension",
    "produced_by",
    "produced_at",
)


def _optional(value: Decimal | None) -> str:
    return fixed(value)


def run_rows(run: RunEvidence, produced_by: str, produced_at: str) -> list[dict[str, str]]:
    """The employee rows for a run, then its control row. Raises if the run does not tie back."""
    control = tie_back(run)
    header = run.header
    common = {
        "pay_run_id": header.pay_run_id,
        "period_start": header.period_start.isoformat(),
        "period_end": header.period_end.isoformat(),
        "payment_date": header.payment_date.isoformat(),
        "currency": run.currency,
        "calculation_version": header.calculation_version,
        "ledger_entry_hash": header.ledger_entry_hash,
        "produced_by": produced_by,
        "produced_at": produced_at,
    }
    rows: list[dict[str, str]] = []
    for line in run.lines:
        rows.append(
            {
                **common,
                "row_type": "employee",
                "employee_number": line.employee_number,
                "employee_name": line.employee_name,
                "gross_pay": fixed(line.gross_pay),
                "total_deductions": fixed(line.total_deductions),
                "net_pay": fixed(line.net_pay),
                "employer_ni": fixed(line.employer_ni),
                "tax_code": line.tax_code,
                "tax_code_source": line.tax_code_source,
                "tax_code_source_reference": line.tax_code_source_reference or "",
                "ni_category": line.ni_category,
                "ni_category_source": line.ni_category_source,
                "ni_primary_threshold": fixed(line.ni_primary_threshold),
                "ni_secondary_threshold": fixed(line.ni_secondary_threshold),
                "ni_upper_earnings_limit": fixed(line.ni_upper_earnings_limit),
                "ni_thresholds_source": line.ni_thresholds_source,
                "statutory_pay": _optional(line.statutory_pay),
                "employee_pension": _optional(line.employee_pension),
                "employer_pension": _optional(line.employer_pension),
            }
        )
    rows.append(
        {
            **common,
            "row_type": "control",
            "gross_pay": fixed(control.gross_pay),
            "total_deductions": fixed(control.total_deductions),
            "net_pay": fixed(control.net_pay),
            "employer_ni": fixed(control.employer_ni),
            "employee_count": str(control.employee_count),
            "stored_gross_pay": fixed(header.stored_gross_pay),
            "stored_total_deductions": fixed(header.stored_total_deductions),
            "stored_net_pay": fixed(header.stored_net_pay),
            "stored_employee_count": str(header.stored_employee_count),
            "stored_employer_ni": fixed(header.stored_employer_ni),
            "tie_back": "PASS",
            "statutory_pay": _optional(control.statutory_pay),
            "employee_pension": _optional(control.employee_pension),
            "employer_pension": _optional(control.employer_pension),
        }
    )
    return rows


@dataclass(frozen=True)
class ExportRecord:
    """The audit record of one export: who made it, when, and exactly what it holds."""

    export_id: str
    tenant_id: str
    period_start: date
    period_end: date
    pay_run_ids: tuple[str, ...]
    produced_by: str
    produced_at: datetime
    row_count: int
    content_sha256: str
    supersedes: str | None = None

    @property
    def key(self) -> tuple[str, date, date]:
        """What identifies an export: the employer and the period, not the run or the time."""
        return (self.tenant_id, self.period_start, self.period_end)


@dataclass(frozen=True)
class EvidenceExport:
    """A finished export: the audit record and the file's bytes."""

    record: ExportRecord
    content: bytes


def build_evidence_export(
    tenant_id: str,
    period_start: date,
    period_end: date,
    runs: Iterable[RunEvidence],
    *,
    export_id: str,
    produced_by: str,
    produced_at: datetime,
) -> EvidenceExport:
    """Build the evidence export for one employer and period, or raise and emit nothing.

    Every run must belong to ``tenant_id`` and cover the export period. Every run
    must tie back. If any does not, no file and no record are produced. The file
    is UTF-8 with a byte-order mark; each run contributes its employee rows and
    then its control row.
    """
    tenant_id = _text("tenant_id", tenant_id)
    export_id = _text("export_id", export_id)
    produced_by = _text("produced_by", produced_by)
    _date("period_start", period_start)
    _date("period_end", period_end)
    if not isinstance(produced_at, datetime) or produced_at.tzinfo is None:
        raise EvidenceError("produced_at must be a timezone-aware datetime")
    produced_utc = produced_at.astimezone(UTC).replace(microsecond=0)
    stamp = produced_utc.strftime("%Y-%m-%dT%H:%M:%SZ")

    run_list = sorted(runs, key=lambda r: r.header.pay_run_id)
    if not run_list:
        raise EvidenceError("there are no pay runs in the period to export")
    seen: set[str] = set()
    for run in run_list:
        header = run.header
        if header.tenant_id != tenant_id:
            raise TenantScopeError(f"run {header.pay_run_id} belongs to another tenant")
        if (header.period_start, header.period_end) != (period_start, period_end):
            raise EvidenceError(
                f"run {header.pay_run_id} covers {header.period_start} to {header.period_end}, "
                f"not {period_start} to {period_end}"
            )
        if header.pay_run_id in seen:
            raise EvidenceError(f"run {header.pay_run_id} is given twice")
        seen.add(header.pay_run_id)

    rows: list[dict[str, str]] = []
    for run in run_list:
        rows.extend(run_rows(run, produced_by, stamp))
    content = csv_bytes(EXPORT_COLUMNS, rows)
    record = ExportRecord(
        export_id=export_id,
        tenant_id=tenant_id,
        period_start=period_start,
        period_end=period_end,
        pay_run_ids=tuple(run.header.pay_run_id for run in run_list),
        produced_by=produced_by,
        produced_at=produced_utc,
        row_count=len(rows),
        content_sha256=hashlib.sha256(content).hexdigest(),
    )
    return EvidenceExport(record=record, content=content)


def register_export(
    existing: Sequence[ExportRecord], new: ExportRecord
) -> tuple[list[ExportRecord], ExportRecord | None]:
    """Add ``new`` to the registry, replacing any earlier export for the same tenant and period.

    Returns the new registry and the record that was replaced, if any. The new
    record's ``supersedes`` names the export it replaced. Exports for another
    tenant, or another period, are left exactly as they were.

    A registry that already holds two exports for one tenant and period is corrupt
    and is refused rather than quietly repaired.
    """
    matches = [record for record in existing if record.key == new.key]
    if len(matches) > 1:
        raise EvidenceError(
            f"the registry already holds {len(matches)} exports for {new.period_start} to "
            f"{new.period_end}; there must be one"
        )
    replaced = matches[0] if matches else None
    kept = [record for record in existing if record.key != new.key]
    stored = replace(new, supersedes=replaced.export_id) if replaced else new
    return [*kept, stored], replaced


__all__ = [
    "CHECK_TIE_BACK",
    "EXPORT_COLUMNS",
    "OPTIONAL_FIELDS",
    "Control",
    "EvidenceError",
    "EvidenceExport",
    "EvidenceLine",
    "EvidenceTieBackError",
    "ExportRecord",
    "RunEvidence",
    "RunHeader",
    "TenantScopeError",
    "build_evidence_export",
    "control_for",
    "register_export",
    "run_rows",
    "tie_back",
]
