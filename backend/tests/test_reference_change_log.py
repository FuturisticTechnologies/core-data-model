"""Reference data change log per tax year (SNOV-457).

Checks that rows are read from the CSV, the statutory seed list and the database shape,
that each rate's changes are listed with old and new value and source, that overlaps,
gaps and vanished rates are found, and what the checks say about the real reference data.
"""
from __future__ import annotations

import csv
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from app.core.reference_change_log import (
    CHANGED,
    CHECK_COVERAGE,
    CHECK_GAP,
    CHECK_OVERLAP,
    CHECK_SOURCE,
    INTRODUCED,
    UNCHANGED,
    ChangeLogError,
    ReferenceRow,
    load_rows,
)
from app.core.statutory_reference import SEED_ROWS

D = Decimal
HANDBOOK = Path(__file__).resolve().parents[2] / "docs" / "handbook"
SRC = "https://www.gov.uk/example"


def row(
    code: str,
    value: str,
    start: str,
    end: str | None,
    year: str = "",
    source: str = SRC,
    **extra: str,
) -> dict[str, str]:
    return {"code": code, "value": value, "valid_from": start, "valid_to": end or "",
            "tax_year": year, "source_url": source, **extra}


def rows(*items: dict[str, str]) -> list[ReferenceRow]:
    return load_rows("test", items)


def test_rows_are_read_from_valid_dates_or_effective_dates() -> None:
    (a,) = rows(row("X", "1.50", "2026-04-06", "2027-04-05"))
    (b,) = load_rows("db", [{"code": "X", "value": D("1.5"), "effective_from": date(2026, 4, 6),
                             "effective_to": None, "tax_year": "2026/27", "source_url": SRC}])
    assert (a.effective_from, a.effective_to) == (date(2026, 4, 6), date(2027, 4, 5))
    assert a.value == D("1.50")
    assert (b.effective_to, b.value, b.tax_year) == (None, D("1.5"), "2026/27")


def test_a_row_without_a_tax_year_gets_the_one_its_start_date_is_in() -> None:
    assert rows(row("X", "1", "2026-04-05", None))[0].tax_year == "2025/26"
    assert rows(row("X", "1", "2026-04-06", None))[0].tax_year == "2026/27"


def test_a_qualifier_column_splits_one_code_into_separate_rates() -> None:
    loaded = load_rows("ni", [row("PT", "1", "2026-04-06", None, period="weekly"),
                              row("PT", "4", "2026-04-06", None, period="monthly")], "period")
    assert [r.qualifier for r in loaded] == ["weekly", "monthly"]
    assert loaded[0].key != loaded[1].key


def test_a_row_that_cannot_be_read_is_refused() -> None:
    cases = (
        (row("", "1", "2026-04-06", None), "no code"),
        (row("X", "1", "", None), "no start date"),
        (row("X", "1", "2026-04-06", "2026-04-05"), "before it starts"),
        (row("X", "abc", "2026-04-06", None), "not a number"),
        (row("X", "1", "06/04/2026", None), "ISO date"),
    )
    for bad, message in cases:
        with pytest.raises(ChangeLogError, match=message):
            rows(bad)
    with pytest.raises(ChangeLogError, match="float"):
        load_rows("t", [{"code": "X", "value": 1.5, "valid_from": "2026-04-06"}])
