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
