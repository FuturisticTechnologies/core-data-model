"""Tax code history: effective-dated codes, overlap rules and audit payloads (SNOV-370).

An employee's tax code changes over time (a new P45, a P6/P9 notice from HMRC,
or a manual correction). Each change is a row with a validity period. This
module holds the rules for those rows, as pure functions over plain values, so
they can be checked without a database. The paye-tax-engine repository stores
the rows and calls these functions on every write and on every pay run.

Rules:

* A code is in force on a pay date when ``valid_from <= pay_date <= valid_to``.
  ``valid_to`` of ``None`` means open-ended.
* Two periods for the same employee may not share a day. Back-to-back periods
  are fine: one ends on 5 June, the next starts on 6 June.
* Every change carries its source (P45, P6/P9 notice or manual) and the acting
  principal who recorded it, and produces an audit payload.
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

#: The sources a tax code change can come from. A P6/P9 notice is HMRC's own
#: instruction; a manual entry is typed by a person. Audit and reconciliation
#: need to tell them apart, so they are separate values.
SOURCE_P45 = "P45"
SOURCE_P6_P9_NOTICE = "P6_P9_NOTICE"
SOURCE_MANUAL = "MANUAL"
SOURCES: tuple[str, ...] = (SOURCE_P45, SOURCE_P6_P9_NOTICE, SOURCE_MANUAL)

#: Same pattern as the employee schema (app/schemas/employee.py). Kept here so
#: this module has no Pydantic dependency; a test checks the two agree.
TAX_CODE_PATTERN = re.compile(
    r"^(BR|D0|D1|NT|0T|K[0-9]{1,4}|[0-9]{1,4}([LMNT]|X)?)$",
    re.IGNORECASE,
)

EVENT_RECORDED = "tax_code.recorded"


class TaxCodeError(ValueError):
    """Base class for tax code history rule violations."""


class TaxCodeOverlapError(TaxCodeError):
    """A new or changed period overlaps an existing one for the same employee."""


class TaxCodeNotFoundError(TaxCodeError):
    """No tax code is recorded for the employee on the requested date."""


@dataclass(frozen=True)
class TaxCodePeriod:
    employee_id: str
    code: str
    valid_from: date
    valid_to: date | None
    source: str
    recorded_by: str
    recorded_at: datetime
    source_reference: str | None = None

    def covers(self, on: date) -> bool:
        if on < self.valid_from:
            return False
        return self.valid_to is None or on <= self.valid_to

    def overlaps(self, other: TaxCodePeriod) -> bool:
        """True if the two periods share at least one day."""
        if self.employee_id != other.employee_id:
            return False
        self_end = self.valid_to or date.max
        other_end = other.valid_to or date.max
        return self.valid_from <= other_end and other.valid_from <= self_end


def validate_code(code: str) -> str:
    """Return the code in upper case, or raise if it is not a recognised pattern."""
    cleaned = code.strip().upper()
    if not TAX_CODE_PATTERN.fullmatch(cleaned):
        raise TaxCodeError(f"unrecognised tax code: {code!r}")
    return cleaned


def validate_source(source: str) -> str:
    if source not in SOURCES:
        raise TaxCodeError(f"source must be one of {', '.join(SOURCES)}, got {source!r}")
    return source


def validate_period(period: TaxCodePeriod) -> TaxCodePeriod:
    """Check one period on its own. Overlap is checked against the others separately."""
    validate_code(period.code)
    validate_source(period.source)
    if not period.recorded_by.strip():
        raise TaxCodeError("every change must name the acting principal who recorded it")
    if period.valid_to is not None and period.valid_to < period.valid_from:
        raise TaxCodeError("valid_to cannot be before valid_from")
    return period


def find_overlaps(periods: Iterable[TaxCodePeriod]) -> list[tuple[TaxCodePeriod, TaxCodePeriod]]:
    """Every pair of periods, for the same employee, that share a day."""
    ordered = sorted(periods, key=lambda p: (p.employee_id, p.valid_from))
    pairs: list[tuple[TaxCodePeriod, TaxCodePeriod]] = []
    for index, first in enumerate(ordered):
        for second in ordered[index + 1 :]:
            if second.employee_id != first.employee_id:
                break
            if first.overlaps(second):
                pairs.append((first, second))
    return pairs


def check_new_period(
    existing: Sequence[TaxCodePeriod],
    new: TaxCodePeriod,
) -> TaxCodePeriod:
    """Validate a new period against the employee's history. Raises on any clash."""
    validate_period(new)
    clashes = [p for p in existing if p.employee_id == new.employee_id and p.overlaps(new)]
    if clashes:
        described = "; ".join(
            f"{p.code} {p.valid_from}..{p.valid_to or 'open'}" for p in clashes
        )
        raise TaxCodeOverlapError(
            f"period {new.code} {new.valid_from}..{new.valid_to or 'open'} overlaps: {described}"
        )
    return new


def code_in_force(
    periods: Iterable[TaxCodePeriod],
    employee_id: str,
    pay_date: date,
) -> TaxCodePeriod:
    """The period in force for an employee on a pay date.

    A historical run passes its own pay date, so it resolves the code that
    applied then, not the one that applies today.
    """
    matches = [
        p for p in periods if p.employee_id == employee_id and p.covers(pay_date)
    ]
    if not matches:
        raise TaxCodeNotFoundError(
            f"no tax code recorded for {employee_id} on {pay_date.isoformat()}"
        )
    if len(matches) > 1:
        # Only reachable if the stored history already breaks the overlap rule.
        raise TaxCodeOverlapError(
            f"{len(matches)} periods cover {employee_id} on {pay_date.isoformat()}"
        )
    return matches[0]


def audit_payload(period: TaxCodePeriod) -> dict[str, Any]:
    """The audit event for one recorded change. Every field is required."""
    return {
        "event_type": EVENT_RECORDED,
        "entity_type": "tax_code_history",
        "entity_id": period.employee_id,
        "code": period.code,
        "valid_from": period.valid_from.isoformat(),
        "valid_to": period.valid_to.isoformat() if period.valid_to else None,
        "source": period.source,
        "source_reference": period.source_reference,
        "acting_principal": period.recorded_by,
        "recorded_at": period.recorded_at.isoformat(),
    }


def period_from_row(row: Mapping[str, str]) -> TaxCodePeriod:
    """Build a period from a CSV-style row (strings), validating it on the way in."""
    valid_to = row.get("valid_to") or None
    return validate_period(
        TaxCodePeriod(
            employee_id=row["employee_id"],
            code=validate_code(row["code"]),
            valid_from=date.fromisoformat(row["valid_from"]),
            valid_to=date.fromisoformat(valid_to) if valid_to else None,
            source=row["source"],
            recorded_by=row["recorded_by"],
            recorded_at=datetime.fromisoformat(row["recorded_at"]),
            source_reference=row.get("source_reference") or None,
        )
    )
