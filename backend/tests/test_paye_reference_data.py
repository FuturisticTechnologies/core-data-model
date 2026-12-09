"""PAYE reference data for 2026/27 (SNOV-365).

``docs/handbook/paye-reference-data.csv`` is the seed for the ``paye`` reference
tables. These tests check it against the values the spec records from the
gov.uk page, check that the figures agree with each other, and check the
validity rules (no overlap, contiguous tax year, one row per code and start
date, a source on every row).
"""
from __future__ import annotations

import csv
from datetime import date, timedelta
from decimal import Decimal
from itertools import pairwise
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SEED = ROOT / "docs" / "handbook" / "paye-reference-data.csv"

TAX_YEAR_START = date(2026, 4, 6)
TAX_YEAR_END = date(2027, 4, 5)

# The values recorded in docs/handbook/paye-reference-data.md, from gov.uk.
EXPECTED = {
    "PERSONAL_ALLOWANCE": ("12570.00", "gbp_per_year"),
    "PA_TAPER_THRESHOLD": ("100000.00", "gbp_per_year"),
    "PA_TAPER_RATIO": ("0.50", "ratio"),
    "BASIC_RATE_BAND": ("37700.00", "gbp_per_year"),
    "BASIC_RATE": ("20.00", "percent"),
    "HIGHER_RATE_THRESHOLD": ("50270.00", "gbp_per_year"),
    "HIGHER_RATE": ("40.00", "percent"),
    "ADDITIONAL_RATE_THRESHOLD": ("125140.00", "gbp_per_year"),
    "ADDITIONAL_RATE": ("45.00", "percent"),
}


def _rows() -> list[dict[str, str]]:
    with SEED.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _value(rows: list[dict[str, str]], code: str) -> Decimal:
    matches = [r for r in rows if r["code"] == code]
    assert len(matches) == 1, f"{code} should have exactly one 2026/27 row"
    return Decimal(matches[0]["value"])


def test_every_expected_code_is_seeded_once() -> None:
    codes = [r["code"] for r in _rows()]
    assert sorted(codes) == sorted(EXPECTED)


def test_values_and_units_match_the_gov_uk_figures() -> None:
    for row in _rows():
        value, unit = EXPECTED[row["code"]]
        assert Decimal(row["value"]) == Decimal(value), row["code"]
        assert row["unit"] == unit, row["code"]


def test_the_bands_agree_with_each_other() -> None:
    rows = _rows()
    allowance = _value(rows, "PERSONAL_ALLOWANCE")
    basic_width = _value(rows, "BASIC_RATE_BAND")
    higher_threshold = _value(rows, "HIGHER_RATE_THRESHOLD")
    assert higher_threshold == allowance + basic_width


def test_the_additional_threshold_is_where_the_allowance_runs_out() -> None:
    rows = _rows()
    taper_start = _value(rows, "PA_TAPER_THRESHOLD")
    allowance = _value(rows, "PERSONAL_ALLOWANCE")
    additional = _value(rows, "ADDITIONAL_RATE_THRESHOLD")
    # Allowance falls £1 per £2 above the taper start, so it reaches zero
    # after another 2 x allowance of income.
    assert additional == taper_start + 2 * allowance


def test_the_taper_ratio_is_one_pound_per_two() -> None:
    assert _value(_rows(), "PA_TAPER_RATIO") == Decimal("0.5")


def test_the_three_rates_are_the_england_wales_and_ni_rates() -> None:
    rows = _rows()
    rates = [_value(rows, code) for code in ("BASIC_RATE", "HIGHER_RATE", "ADDITIONAL_RATE")]
    assert rates == [Decimal("20"), Decimal("40"), Decimal("45")]


def test_every_row_covers_the_whole_2026_27_tax_year() -> None:
    for row in _rows():
        assert row["tax_year"] == "2026/27"
        assert date.fromisoformat(row["valid_from"]) == TAX_YEAR_START, row["code"]
        assert date.fromisoformat(row["valid_to"]) == TAX_YEAR_END, row["code"]


def test_validity_is_ordered() -> None:
    for row in _rows():
        assert date.fromisoformat(row["valid_from"]) <= date.fromisoformat(row["valid_to"])


def test_no_two_rows_for_one_code_overlap() -> None:
    by_code: dict[str, list[tuple[date, date]]] = {}
    for row in _rows():
        by_code.setdefault(row["code"], []).append(
            (date.fromisoformat(row["valid_from"]), date.fromisoformat(row["valid_to"]))
        )
    for code, spans in by_code.items():
        spans.sort()
        for (_, earlier_end), (later_start, _) in pairwise(spans):
            assert earlier_end < later_start, code


def test_one_row_per_code_and_start_date() -> None:
    keys = [(r["code"], r["valid_from"]) for r in _rows()]
    assert len(keys) == len(set(keys)), "the seed key (code, valid_from) must be unique"


def test_a_pay_date_inside_the_year_resolves_to_exactly_one_row_per_code() -> None:
    rows = _rows()
    pay_date = date(2026, 7, 31)
    for code in EXPECTED:
        covering = [
            r
            for r in rows
            if r["code"] == code
            and date.fromisoformat(r["valid_from"]) <= pay_date <= date.fromisoformat(r["valid_to"])
        ]
        assert len(covering) == 1, code


def test_a_pay_date_outside_the_seeded_years_resolves_to_nothing() -> None:
    # No 2025/26 rows are seeded yet, so a 2025 pay date must find no row.
    rows = _rows()
    pay_date = date(2025, 7, 31)
    covering = [
        r
        for r in rows
        if date.fromisoformat(r["valid_from"])
        <= pay_date
        <= date.fromisoformat(r["valid_to"])
    ]
    assert covering == []


def test_every_row_names_a_gov_uk_source_and_quotes_it() -> None:
    for row in _rows():
        assert row["source_url"].startswith("https://www.gov.uk/"), row["code"]
        assert row["source_note"].strip(), row["code"]


def test_tax_year_length_is_one_year() -> None:
    assert timedelta(days=364) == TAX_YEAR_END - TAX_YEAR_START
