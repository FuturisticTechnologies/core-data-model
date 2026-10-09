"""Expanded HMRC NI category catalogue (SNOV-378).

``docs/handbook/ni-category-catalog.csv`` is the reference list of every NI
category letter the framework serves. The catalogue in ``payroll_framework`` is
generated from it, so these tests check that the three places agree: the
catalogue, the CSV, and the rate matrix. They also check the framework endpoint
returns each category's description and applicability, so the Angular selector
picks up new categories without a frontend change.
"""
from __future__ import annotations

import csv
from decimal import Decimal
from pathlib import Path

from app.core.ni_reference import CATEGORIES, UPPER_SECONDARY_CODES
from app.core.payroll_framework import NI_CATEGORIES, NI_CATEGORY_CODES
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
CATALOG = ROOT / "docs" / "handbook" / "ni-category-catalog.csv"
RATES = ROOT / "docs" / "handbook" / "ni-category-rates.csv"

EXPECTED_CODES = {"A", "B", "C", "D", "E", "F", "H", "I", "J", "K", "L", "M", "N", "S", "V", "Z"}
NEW_CODES = {"D", "E", "F", "I", "K", "L", "N", "S"}
GROUPS = {
    "standard",
    "reduced",
    "pension_age",
    "investment_zone",
    "freeport",
    "apprentice",
    "deferred",
    "under_21",
    "veteran",
}
EMPLOYEE_CONTRIBUTIONS = {"standard", "reduced", "nil", "deferred"}


def _catalog() -> list[dict[str, str]]:
    with CATALOG.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _rates() -> list[dict[str, str]]:
    with RATES.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def test_the_catalogue_covers_every_expected_letter_once() -> None:
    codes = [item["code"] for item in NI_CATEGORIES]
    assert len(codes) == len(set(codes))
    assert set(codes) == EXPECTED_CODES


def test_the_new_letters_are_accepted_by_the_employee_schema() -> None:
    assert NEW_CODES <= NI_CATEGORY_CODES


def test_the_csv_and_the_generated_catalogue_agree() -> None:
    csv_rows = {row["code"]: row for row in _catalog()}
    generated = {item["code"]: item for item in NI_CATEGORIES}
    assert set(csv_rows) == set(generated)
    for code, row in csv_rows.items():
        assert generated[code]["label"] == row["label"], code
        assert generated[code]["description"] == row["description"], code
        assert generated[code]["applicability"] == row["applicability"], code


def test_every_category_has_a_label_description_and_applicability() -> None:
    for item in NI_CATEGORIES:
        for field in ("label", "description", "applicability"):
            assert item[field].strip(), f"{item['code']} has no {field}"


def test_every_category_has_a_known_group_and_employee_treatment() -> None:
    for row in _catalog():
        assert row["group"] in GROUPS, row["code"]
        assert row["employee_contributions"] in EMPLOYEE_CONTRIBUTIONS, row["code"]


def test_the_catalogue_covers_each_requested_treatment() -> None:
    groups = {row["group"] for row in _catalog()}
    # standard, reduced, deferred, pension age, under-21, apprentice, veteran,
    # Freeport and Investment Zone. "Exempt" is shown as nil employee contributions.
    assert {
        "standard",
        "reduced",
        "deferred",
        "pension_age",
        "under_21",
        "apprentice",
        "veteran",
        "freeport",
        "investment_zone",
    } <= groups
    assert any(row["employee_contributions"] == "nil" for row in _catalog())


def test_nil_employee_contributions_match_zero_rates() -> None:
    rates = {row["category"]: row for row in _rates()}
    for row in _catalog():
        if row["employee_contributions"] == "nil":
            rate = rates[row["code"]]
            assert Decimal(rate["employee_rate_pt_to_uel_pct"]) == 0, row["code"]
            assert Decimal(rate["employee_rate_above_uel_pct"]) == 0, row["code"]


def test_the_rate_matrix_covers_exactly_the_catalogue() -> None:
    assert {row["category"] for row in _rates()} == EXPECTED_CODES
    assert set(CATEGORIES) == EXPECTED_CODES


def test_each_category_threshold_matches_the_rate_matrix() -> None:
    rates = {row["category"]: row["upper_secondary_threshold_code"] or None for row in _rates()}
    for row in _catalog():
        expected = row["upper_secondary_threshold_code"] or None
        assert rates[row["code"]] == expected, row["code"]


def test_every_threshold_code_is_a_known_upper_secondary_threshold() -> None:
    for row in _catalog():
        code = row["upper_secondary_threshold_code"]
        if code:
            assert code in UPPER_SECONDARY_CODES, row["code"]


def test_the_framework_endpoint_serves_descriptions_and_applicability(
    client: TestClient,
    auth_headers: dict[str, str],
) -> None:
    response = client.get("/api/v1/framework", headers=auth_headers)
    assert response.status_code == 200
    served = {item["code"]: item for item in response.json()["ni_categories"]}
    assert set(served) == EXPECTED_CODES
    for code, item in served.items():
        assert item["description"].strip(), code
        assert item["applicability"].strip(), code
        assert item["label"].strip(), code
