"""National Insurance reference data for 2026/27 (SNOV-377).

Checks the seed files against the figures the spec records from the gov.uk page,
the internal consistency of the figures, the pay-date resolution rules, and the
agreement between the category matrix and the framework catalogue.
"""
from __future__ import annotations

import csv
from datetime import date
from decimal import Decimal
from itertools import pairwise
from pathlib import Path

import pytest
from app.core.ni_reference import (
    CATEGORIES,
    NiRateNotFoundError,
    NiReferenceError,
    NiThresholdNotFoundError,
    check_threshold_order,
    load_category_rates,
    load_thresholds,
    rate_in_force,
    threshold_in_force,
)
from app.core.payroll_framework import NI_CATEGORY_CODES

ROOT = Path(__file__).resolve().parents[2]
THRESHOLDS_CSV = ROOT / "docs" / "handbook" / "ni-reference-data.csv"
RATES_CSV = ROOT / "docs" / "handbook" / "ni-category-rates.csv"

# The figures recorded in docs/handbook/ni-reference-data.md, from gov.uk.
EXPECTED_THRESHOLDS = {
    ("ST", "weekly"): "96",
    ("ST", "monthly"): "417",
    ("ST", "annual"): "5000",
    ("LEL", "weekly"): "129",
    ("LEL", "monthly"): "559",
    ("LEL", "annual"): "6708",
    ("PT", "weekly"): "242",
    ("PT", "monthly"): "1048",
    ("PT", "annual"): "12570",
    ("UEL", "weekly"): "967",
    ("UEL", "monthly"): "4189",
    ("UEL", "annual"): "50270",
    ("UST_UNDER21", "weekly"): "967",
    ("UST_UNDER21", "monthly"): "4189",
    ("UST_UNDER21", "annual"): "50270",
    ("UST_APPRENTICE", "weekly"): "967",
    ("UST_APPRENTICE", "monthly"): "4189",
    ("UST_APPRENTICE", "annual"): "50270",
    ("UST_VETERAN", "weekly"): "967",
    ("UST_VETERAN", "monthly"): "4189",
    ("UST_VETERAN", "annual"): "50270",
    ("FIUST", "weekly"): "481",
    ("FIUST", "monthly"): "2083",
    ("FIUST", "annual"): "25000",
}

# Category, employee PT-UEL, employee above UEL, employer ST-UST, employer above UST, UST code
EXPECTED_RATES = {
    "A": ("8", "2", "15", "15", None),
    "B": ("1.85", "2", "15", "15", None),
    "C": ("0", "0", "15", "15", None),
    "H": ("8", "2", "0", "15", "UST_APPRENTICE"),
    "J": ("2", "2", "15", "15", None),
    "M": ("8", "2", "0", "15", "UST_UNDER21"),
    "V": ("8", "2", "0", "15", "UST_VETERAN"),
    "Z": ("2", "2", "0", "15", "UST_UNDER21"),
    "D": ("2", "2", "0", "15", "FIUST"),
    "E": ("1.85", "2", "0", "15", "FIUST"),
    "F": ("8", "2", "0", "15", "FIUST"),
    "I": ("1.85", "2", "0", "15", "FIUST"),
    "K": ("0", "0", "0", "15", "FIUST"),
    "L": ("2", "2", "0", "15", "FIUST"),
    "N": ("8", "2", "0", "15", "FIUST"),
    "S": ("0", "0", "0", "15", "FIUST"),
}


def _csv_rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _thresholds():  # type: ignore[no-untyped-def]
    return load_thresholds(_csv_rows(THRESHOLDS_CSV))


def _rates():  # type: ignore[no-untyped-def]
    return load_category_rates(_csv_rows(RATES_CSV))


# --- Acceptance: values match HMRC published NI rates for 2026/27 -----------


def test_thresholds_match_the_gov_uk_figures() -> None:
    seeded = {(t.code, t.period): t.value for t in _thresholds()}
    assert set(seeded) == set(EXPECTED_THRESHOLDS)
    for key, expected in EXPECTED_THRESHOLDS.items():
        assert seeded[key] == Decimal(expected), key


def test_category_rates_match_the_gov_uk_figures() -> None:
    seeded = {r.category: r for r in _rates()}
    assert set(seeded) == set(EXPECTED_RATES)
    for category, (pt_uel, above_uel, st_ust, above_ust, ust) in EXPECTED_RATES.items():
        row = seeded[category]
        assert row.employee_rate_pt_to_uel == Decimal(pt_uel), category
        assert row.employee_rate_above_uel == Decimal(above_uel), category
        assert row.employer_rate_st_to_ust == Decimal(st_ust), category
        assert row.employer_rate_above_ust == Decimal(above_ust), category
        assert row.upper_secondary_threshold_code == ust, category


def test_the_order_holds_on_every_pay_basis() -> None:
    assert check_threshold_order(_thresholds(), date(2026, 7, 1)) == []


def test_the_order_check_catches_a_broken_set() -> None:
    rows = _thresholds()
    broken = [
        t if not (t.code == "PT" and t.period == "annual") else
        type(t)(code=t.code, period=t.period, value=Decimal("100"),
                valid_from=t.valid_from, valid_to=t.valid_to)
        for t in rows
    ]
    assert any("annual" in problem for problem in check_threshold_order(broken, date(2026, 7, 1)))


# --- Acceptance: historical runs resolve rates by pay date ------------------


def test_a_pay_date_resolves_the_threshold_in_force() -> None:
    pt = threshold_in_force(_thresholds(), "PT", "monthly", date(2026, 7, 31))
    assert pt.value == Decimal("1048")


def test_a_pay_date_resolves_the_category_rate_in_force() -> None:
    rate = rate_in_force(_rates(), "M", date(2026, 7, 31))
    assert rate.upper_secondary_threshold_code == "UST_UNDER21"


def test_a_pay_date_outside_the_seeded_year_is_an_error() -> None:
    with pytest.raises(NiThresholdNotFoundError):
        threshold_in_force(_thresholds(), "PT", "annual", date(2025, 7, 31))
    with pytest.raises(NiRateNotFoundError):
        rate_in_force(_rates(), "A", date(2025, 7, 31))


def test_a_threshold_is_never_defaulted() -> None:
    with pytest.raises(NiThresholdNotFoundError):
        threshold_in_force(_thresholds(), "NOT_A_CODE", "annual", date(2026, 7, 31))


# --- Acceptance: seed idempotent --------------------------------------------


def test_threshold_key_is_unique() -> None:
    keys = [(r["code"], r["period"], r["valid_from"]) for r in _csv_rows(THRESHOLDS_CSV)]
    assert len(keys) == len(set(keys))


def test_category_key_is_unique() -> None:
    keys = [(r["category"], r["valid_from"]) for r in _csv_rows(RATES_CSV)]
    assert len(keys) == len(set(keys))


def test_loading_the_seed_twice_gives_the_same_rows() -> None:
    assert _thresholds() == _thresholds()
    assert _rates() == _rates()


# --- Consistency checks -----------------------------------------------------


def test_weekly_monthly_and_annual_agree_to_within_rounding() -> None:
    values = {(t.code, t.period): t.value for t in _thresholds()}
    for code in ("ST", "LEL", "PT", "UEL", "UST_UNDER21", "UST_APPRENTICE", "UST_VETERAN", "FIUST"):
        weekly = values[(code, "weekly")] * 52
        annual = values[(code, "annual")]
        assert abs(weekly - annual) <= Decimal("52"), code
        monthly = values[(code, "monthly")] * 12
        assert abs(monthly - annual) <= Decimal("12"), code


def test_the_categories_match_the_framework_catalogue() -> None:
    assert set(CATEGORIES) == set(NI_CATEGORY_CODES)


def test_upper_secondary_thresholds_by_category() -> None:
    with_ust = {r.category for r in _rates() if r.upper_secondary_threshold_code}
    assert with_ust == {"D", "E", "F", "H", "I", "K", "L", "M", "N", "S", "V", "Z"}
    freeport_or_zone = {r.category for r in _rates() if r.upper_secondary_threshold_code == "FIUST"}
    assert freeport_or_zone == {"D", "E", "F", "I", "K", "L", "N", "S"}


def test_no_two_category_rows_overlap() -> None:
    by_category: dict[str, list[tuple[date, date]]] = {}
    for row in _rates():
        by_category.setdefault(row.category, []).append((row.valid_from, row.valid_to or date.max))
    for category, spans in by_category.items():
        spans.sort()
        for (_, earlier_end), (later_start, _) in pairwise(spans):
            assert earlier_end < later_start, category


def test_no_two_threshold_rows_overlap() -> None:
    by_key: dict[tuple[str, str], list[tuple[date, date]]] = {}
    for row in _thresholds():
        by_key.setdefault((row.code, row.period), []).append(
            (row.valid_from, row.valid_to or date.max)
        )
    for key, spans in by_key.items():
        spans.sort()
        for (_, earlier_end), (later_start, _) in pairwise(spans):
            assert earlier_end < later_start, key


def test_an_unknown_category_is_refused_on_load() -> None:
    with pytest.raises(NiReferenceError, match="unknown NI category"):
        load_category_rates([
            {
                "category": "X",
                "employee_rate_pt_to_uel_pct": "8",
                "employee_rate_above_uel_pct": "2",
                "employer_rate_st_to_ust_pct": "15",
                "employer_rate_above_ust_pct": "15",
                "upper_secondary_threshold_code": "",
                "valid_from": "2026-04-06",
                "valid_to": "2027-04-05",
            }
        ])


def test_an_unknown_period_is_refused_on_load() -> None:
    with pytest.raises(NiReferenceError, match="period"):
        load_thresholds([
            {
                "code": "PT",
                "period": "fortnightly",
                "value": "1",
                "valid_from": "2026-04-06",
                "valid_to": "2027-04-05",
            }
        ])
