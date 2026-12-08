"""Reference data change log per tax year (SNOV-457).

PAYE, NI and statutory reference data are effective-dated rows: a rate, threshold or
limit has a value, a start date, an optional end date and a source. This module turns
those rows into a change log per tax year, and checks that the effective periods of
each rate line up: no overlap, no gap, and no rate that quietly disappears in a new
tax year.

Pure functions over plain rows, so the same checks run on the seed CSV files, on the
statutory seed list and on rows read from the database.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from itertools import pairwise
from typing import Any

from app.core.report_export import csv_bytes
from app.core.statutory_reference import tax_year_for

CHECK_OVERLAP = "REF-OVL-01"
CHECK_GAP = "REF-GAP-01"
CHECK_COVERAGE = "REF-COV-01"
CHECK_SOURCE = "REF-SRC-01"

INTRODUCED = "introduced"
CHANGED = "changed"
UNCHANGED = "unchanged"

ONE_DAY = timedelta(days=1)


class ChangeLogError(ValueError):
    """A reference row that cannot be read."""


@dataclass(frozen=True)
class ReferenceRow:
    """One effective-dated reference row, reduced to what the change log needs."""

    dataset: str
    code: str
    qualifier: str
    tax_year: str
    value: Decimal
    effective_from: date
    effective_to: date | None
    source: str

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.dataset, self.code, self.qualifier)


def _day(name: str, value: Any) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError as exc:
        raise ChangeLogError(f"{name} is not an ISO date: {value!r}") from exc


def _pick(row: Mapping[str, Any], *names: str) -> Any:
    for name in names:
        if name in row:
            return row[name]
    return None


def load_rows(
    dataset: str, rows: Iterable[Mapping[str, Any]], qualifier_field: str | None = None
) -> list[ReferenceRow]:
    """Read rows from a CSV file, the statutory seed list or the database.

    Accepts ``valid_from``/``valid_to`` or ``effective_from``/``effective_to``. A row
    with no ``tax_year`` gets the tax year its start date falls in. ``qualifier_field``
    names a column that splits one code into separate rates, such as the NI period.
    """
    loaded: list[ReferenceRow] = []
    for row in rows:
        code = str(row.get("code", "")).strip()
        if not code:
            raise ChangeLogError(f"{dataset}: a row has no code")
        start = _day("valid_from", _pick(row, "valid_from", "effective_from"))
        end = _day("valid_to", _pick(row, "valid_to", "effective_to"))
        if start is None:
            raise ChangeLogError(f"{dataset} {code}: a row has no start date")
        if end is not None and end < start:
            raise ChangeLogError(f"{dataset} {code}: row ends {end} before it starts {start}")
        raw = row.get("value")
        if isinstance(raw, float):
            raise ChangeLogError(f"{dataset} {code}: value must not be a float")
        try:
            value = raw if isinstance(raw, Decimal) else Decimal(str(raw).strip())
        except Exception as exc:
            raise ChangeLogError(f"{dataset} {code}: value is not a number: {raw!r}") from exc
        loaded.append(
            ReferenceRow(
                dataset=dataset,
                code=code,
                qualifier=str(row.get(qualifier_field, "")).strip() if qualifier_field else "",
                tax_year=str(row.get("tax_year") or tax_year_for(start)),
                value=value,
                effective_from=start,
                effective_to=end,
                source=str(row.get("source_url") or "").strip(),
            )
        )
    return loaded


@dataclass(frozen=True)
class Change:
    """One row in the change log: a rate's value over an effective period."""

    tax_year: str
    dataset: str
    code: str
    qualifier: str
    effective_from: date
    effective_to: date | None
    change_type: str
    old_value: Decimal | None
    new_value: Decimal
    source: str


def _groups(rows: Iterable[ReferenceRow]) -> dict[tuple[str, str, str], list[ReferenceRow]]:
    groups: dict[tuple[str, str, str], list[ReferenceRow]] = defaultdict(list)
    for row in rows:
        groups[row.key].append(row)
    for group in groups.values():
        group.sort(key=lambda r: (r.effective_from, r.effective_to or date.max))
    return dict(sorted(groups.items()))


def changes_for(rows: Iterable[ReferenceRow]) -> list[Change]:
    """Every period of every rate with its old and new value.

    The first period of a rate is ``introduced`` (no old value). A later period with a
    different value is ``changed``; with the same value it is ``unchanged``, which is a
    rollover into a new period and not a change in the rate.
    """
    changes: list[Change] = []
    for group in _groups(rows).values():
        previous: ReferenceRow | None = None
        for row in group:
            if previous is None:
                kind, old = INTRODUCED, None
            else:
                kind = UNCHANGED if row.value == previous.value else CHANGED
                old = previous.value
            changes.append(
                Change(
                    row.tax_year, row.dataset, row.code, row.qualifier, row.effective_from,
                    row.effective_to, kind, old, row.value, row.source,
                )
            )
            previous = row
    changes.sort(key=lambda c: (c.tax_year, c.effective_from, c.dataset, c.code, c.qualifier))
    return changes


@dataclass(frozen=True)
class Finding:
    """A problem in the effective periods of a rate."""

    check: str
    dataset: str
    code: str
    qualifier: str
    detail: str


def _label(row: ReferenceRow) -> str:
    end = row.effective_to.isoformat() if row.effective_to else "open"
    return f"{row.effective_from.isoformat()} to {end}"


def check_periods(rows: Iterable[ReferenceRow]) -> list[Finding]:
    """Overlaps and gaps between the periods of each rate, and rows with no source.

    Periods are checked in start order. Back-to-back periods (one ends on 5 April, the
    next starts on 6 April) are correct. A period that starts before the previous one
    ends overlaps, and an open-ended period followed by another one overlaps too.
    """
    findings: list[Finding] = []
    for (dataset, code, qualifier), group in _groups(rows).items():
        for row in group:
            if not row.source:
                findings.append(
                    Finding(CHECK_SOURCE, dataset, code, qualifier,
                            f"the row for {_label(row)} has no source")
                )
        for before, after in pairwise(group):
            if before.effective_to is None or after.effective_from <= before.effective_to:
                findings.append(
                    Finding(CHECK_OVERLAP, dataset, code, qualifier,
                            f"{_label(before)} overlaps {_label(after)}")
                )
            elif after.effective_from > before.effective_to + ONE_DAY:
                missing = (after.effective_from - before.effective_to - ONE_DAY).days
                findings.append(
                    Finding(CHECK_GAP, dataset, code, qualifier,
                            f"{missing} uncovered day(s) between "
                            f"{_label(before)} and {_label(after)}")
                )
    return findings


def _next_year(tax_year: str) -> str:
    start = int(tax_year[:4]) + 1
    return f"{start}/{(start + 1) % 100:02d}"


def check_coverage(rows: Iterable[ReferenceRow]) -> list[Finding]:
    """A rate that has rows for a tax year but none for the next, while the dataset does.

    The dataset moving on to a new tax year without a rate that was there before is how
    a value silently goes missing, so it is named rather than left for a lookup to fail.
    """
    rows = list(rows)
    years: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        years[row.dataset].add(row.tax_year)
    findings: list[Finding] = []
    for (dataset, code, qualifier), group in _groups(rows).items():
        have = {r.tax_year for r in group}
        for year in sorted(have):
            following = _next_year(year)
            if following in years[dataset] and following not in have:
                findings.append(
                    Finding(CHECK_COVERAGE, dataset, code, qualifier,
                            f"has rows for {year} but none for {following}")
                )
    return findings


@dataclass(frozen=True)
class ChangeLog:
    changes: tuple[Change, ...]
    findings: tuple[Finding, ...]

    def changes_only(self) -> tuple[Change, ...]:
        """Introductions and real changes, leaving out unchanged rollovers."""
        return tuple(c for c in self.changes if c.change_type != UNCHANGED)

    def by_tax_year(self, include_unchanged: bool = False) -> dict[str, list[Change]]:
        """The log grouped by tax year, oldest first."""
        source = self.changes if include_unchanged else self.changes_only()
        grouped: dict[str, list[Change]] = defaultdict(list)
        for change in source:
            grouped[change.tax_year].append(change)
        return dict(sorted(grouped.items()))

    @property
    def is_clean(self) -> bool:
        return not self.findings


def build_change_log(rows: Iterable[ReferenceRow]) -> ChangeLog:
    """The change log and every finding for the rows given."""
    rows = list(rows)
    findings = [*check_periods(rows), *check_coverage(rows)]
    findings.sort(key=lambda f: (f.dataset, f.code, f.qualifier, f.check))
    return ChangeLog(tuple(changes_for(rows)), tuple(findings))


CHANGE_COLUMNS: tuple[str, ...] = (
    "tax_year", "dataset", "code", "qualifier", "effective_from", "effective_to",
    "change_type", "old_value", "new_value", "source_url",
)
FINDING_COLUMNS: tuple[str, ...] = ("check", "dataset", "code", "qualifier", "detail")


def _plain(value: Decimal | None) -> str:
    return "" if value is None else format(value, "f")


def change_rows(log: ChangeLog, include_unchanged: bool = False) -> list[dict[str, str]]:
    """The change log as rows: values as plain decimals, an open end as an empty cell."""
    source = log.changes if include_unchanged else log.changes_only()
    return [
        {
            "tax_year": c.tax_year,
            "dataset": c.dataset,
            "code": c.code,
            "qualifier": c.qualifier,
            "effective_from": c.effective_from.isoformat(),
            "effective_to": c.effective_to.isoformat() if c.effective_to else "",
            "change_type": c.change_type,
            "old_value": _plain(c.old_value),
            "new_value": _plain(c.new_value),
            "source_url": c.source,
        }
        for c in source
    ]


def finding_rows(log: ChangeLog) -> list[dict[str, str]]:
    return [
        {"check": f.check, "dataset": f.dataset, "code": f.code,
         "qualifier": f.qualifier, "detail": f.detail}
        for f in log.findings
    ]


def change_csv(log: ChangeLog, include_unchanged: bool = False) -> bytes:
    """The change log in the shared finance CSV format (UTF-8 with BOM, every field quoted)."""
    return csv_bytes(CHANGE_COLUMNS, change_rows(log, include_unchanged))


def finding_csv(log: ChangeLog) -> bytes:
    return csv_bytes(FINDING_COLUMNS, finding_rows(log))


__all__ = [
    "CHANGED",
    "CHANGE_COLUMNS",
    "CHECK_COVERAGE",
    "CHECK_GAP",
    "CHECK_OVERLAP",
    "CHECK_SOURCE",
    "FINDING_COLUMNS",
    "INTRODUCED",
    "UNCHANGED",
    "Change",
    "ChangeLog",
    "ChangeLogError",
    "Finding",
    "ReferenceRow",
    "build_change_log",
    "change_csv",
    "change_rows",
    "changes_for",
    "check_coverage",
    "check_periods",
    "finding_csv",
    "finding_rows",
    "load_rows",
]
