"""Pay run NI totals and employer payroll cost (SNOV-384).

Tests for ``app.core.pay_run_ni_totals``: the tie-out rule (exact, to the penny),
the employer cost definition, rounding, and refusal of floats and missing fields.
The worked example is checked against the 2026/27 monthly NI thresholds and rates
in the reference data, so the example cannot drift from the seed.
"""
from __future__ import annotations

import csv
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from app.core.ni_reference import load_thresholds
from app.core.pay_run_ni_totals import (
    CHECK_CODE,
    PayRunTotalsError,
    check_stored_totals,
    employer_payroll_cost,
    money,
    tie_out,
    totals_from_lines,
)

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "docs" / "handbook" / "pay-run-ni-totals-example.csv"
NI_THRESHOLDS = ROOT / "docs" / "handbook" / "ni-reference-data.csv"
PAY_DATE = date(2026, 7, 31)


def _example() -> tuple[list[dict[str, str]], dict[str, str]]:
    with EXAMPLE.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    lines = [r for r in rows if r["record_type"] == "line"]
    run = next(r for r in rows if r["record_type"] == "run")
    return lines, run


def _stored(run: dict[str, str]) -> dict[str, str]:
    return {
        "gross_earnings": run["gross_earnings"],
        "employee_ni_total": run["employee_ni_total"],
        "employer_ni_total": run["employer_ni_total"],
        "employer_payroll_cost": run["employer_payroll_cost"],
    }


def _lines(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    return [
        {
            "gross_pay": r["gross_pay"],
            "employee_ni": r["employee_ni"],
            "employer_ni": r["employer_ni"],
        }
        for r in rows
    ]


# --- Acceptance: stored totals tie exactly to the line sums -----------------


def test_the_example_run_ties_out() -> None:
    lines, run = _example()
    assert check_stored_totals(_stored(run), _lines(lines)) == []


def test_stored_totals_that_tie_pass() -> None:
    lines = [{"gross_pay": "1000.00", "employee_ni": "50.00", "employer_ni": "100.00"}]
    stored = {
        "gross_earnings": "1000.00",
        "employee_ni_total": "50.00",
        "employer_ni_total": "100.00",
        "employer_payroll_cost": "1100.00",
    }
    assert check_stored_totals(stored, lines) == []


def test_a_one_penny_difference_is_a_mismatch() -> None:
    lines = [{"gross_pay": "1000.00", "employee_ni": "50.00", "employer_ni": "100.00"}]
    stored = {
        "gross_earnings": "1000.00",
        "employee_ni_total": "50.00",
        "employer_ni_total": "100.00",
        "employer_payroll_cost": "1100.01",
    }
    mismatches = check_stored_totals(stored, lines)
    assert [m.field for m in mismatches] == ["employer_payroll_cost"]
    assert mismatches[0].difference == Decimal("0.01")


def test_a_stored_gross_that_does_not_tie_fails() -> None:
    lines = [{"gross_pay": "1000.00", "employee_ni": "0.00", "employer_ni": "0.00"}]
    stored = {
        "gross_earnings": "999.00",
        "employee_ni_total": "0.00",
        "employer_ni_total": "0.00",
        "employer_payroll_cost": "999.00",
    }
    fields = {m.field for m in check_stored_totals(stored, lines)}
    assert {"gross_earnings", "employer_payroll_cost"} <= fields


def test_tie_out_raises_on_a_mismatch() -> None:
    lines = [{"gross_pay": "1000.00", "employee_ni": "50.00", "employer_ni": "100.00"}]
    stored = {
        "gross_earnings": "1000.00",
        "employee_ni_total": "51.00",
        "employer_ni_total": "100.00",
        "employer_payroll_cost": "1100.00",
    }
    with pytest.raises(PayRunTotalsError, match="employee_ni_total"):
        tie_out(stored, lines)


def test_mismatches_carry_the_check_code() -> None:
    lines = [{"gross_pay": "1000.00", "employee_ni": "50.00", "employer_ni": "100.00"}]
    stored = {
        "gross_earnings": "1000.00",
        "employee_ni_total": "50.00",
        "employer_ni_total": "100.00",
        "employer_payroll_cost": "1.00",
    }
    mismatch = check_stored_totals(stored, lines)[0]
    assert str(mismatch).startswith(CHECK_CODE)
    assert CHECK_CODE == "PR-NI-01"


# --- Employer cost definition ----------------------------------------------


def test_employer_cost_is_gross_plus_employer_ni() -> None:
    assert employer_payroll_cost(Decimal("2500.00"), Decimal("312.45")) == Decimal("2812.45")


def test_employee_ni_is_not_in_employer_cost() -> None:
    lines = [{"gross_pay": "1000.00", "employee_ni": "500.00", "employer_ni": "100.00"}]
    totals = totals_from_lines(lines)
    assert totals.employer_payroll_cost == Decimal("1100.00")


def test_totals_from_lines_sums_each_field() -> None:
    lines, _ = _example()
    totals = totals_from_lines(_lines(lines))
    assert totals.gross_earnings == Decimal("4300.00")
    assert totals.employee_ni_total == Decimal("176.32")
    assert totals.employer_ni_total == Decimal("519.90")
    assert totals.employer_payroll_cost == Decimal("4819.90")


# --- Worked example against the reference rates -----------------------------


def test_example_lines_match_the_2026_27_monthly_rates() -> None:
    with NI_THRESHOLDS.open(encoding="utf-8", newline="") as handle:
        thresholds = load_thresholds(csv.DictReader(handle))

    def value(code: str) -> Decimal:
        return next(
            t.value
            for t in thresholds
            if t.code == code and t.period == "monthly" and t.covers(PAY_DATE)
        )

    st = value("ST")
    pt = value("PT")
    lines, _ = _example()
    for line in lines:
        gross = Decimal(line["gross_pay"])
        employee = ((gross - pt) * Decimal("0.08")).quantize(Decimal("0.01"))
        employer = ((gross - st) * Decimal("0.15")).quantize(Decimal("0.01"))
        assert employee == Decimal(line["employee_ni"]), line["employee_number"]
        assert employer == Decimal(line["employer_ni"]), line["employee_number"]


# --- Rounding and input rules ----------------------------------------------


def test_rounding_is_half_up_to_the_penny() -> None:
    assert money("0.005") == Decimal("0.01")
    assert money("0.004") == Decimal("0.00")
    assert money("10.125") == Decimal("10.13")


def test_a_float_is_refused() -> None:
    with pytest.raises(PayRunTotalsError, match="float"):
        money(12.34)


def test_a_line_missing_an_ni_field_is_an_error_not_zero() -> None:
    with pytest.raises(PayRunTotalsError, match="employer_ni"):
        totals_from_lines([{"gross_pay": "1000.00", "employee_ni": "50.00"}])


def test_a_stored_run_missing_a_total_is_an_error() -> None:
    with pytest.raises(PayRunTotalsError, match="employer_payroll_cost"):
        check_stored_totals(
            {"gross_earnings": "1.00", "employee_ni_total": "0.00", "employer_ni_total": "0.00"},
            [{"gross_pay": "1.00", "employee_ni": "0.00", "employer_ni": "0.00"}],
        )


def test_a_non_numeric_amount_is_refused() -> None:
    with pytest.raises(PayRunTotalsError):
        money("twelve")


def test_a_blank_amount_counts_as_zero() -> None:
    assert money("") == Decimal("0.00")
