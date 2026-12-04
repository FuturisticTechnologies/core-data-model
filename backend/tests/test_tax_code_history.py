"""Tax code history rules (SNOV-370).

Pure-function tests for ``app.core.tax_code_history``. They cover the three
acceptance criteria: overlapping periods are refused, a historical pay run uses
the code in force on its pay date, and every change is audited with its source
and acting principal. The example history file is loaded through the same
validation the store will use, so the documented example is known to be valid.
"""
from __future__ import annotations

import csv
import re
from datetime import date, datetime
from pathlib import Path

import pytest
from app.core.tax_code_history import (
    EVENT_RECORDED,
    SOURCE_MANUAL,
    SOURCE_P6_P9_NOTICE,
    SOURCE_P45,
    SOURCES,
    TAX_CODE_PATTERN,
    TaxCodeError,
    TaxCodeNotFoundError,
    TaxCodeOverlapError,
    TaxCodePeriod,
    audit_payload,
    check_new_period,
    code_in_force,
    find_overlaps,
    period_from_row,
    validate_code,
)

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "docs" / "handbook" / "tax-code-history-example.csv"
SOURCES_CSV = ROOT / "docs" / "handbook" / "tax-code-sources.csv"
RECORDED_AT = datetime.fromisoformat("2026-04-03T09:00:00+01:00")


def _period(
    code: str = "1257L",
    valid_from: date = date(2026, 4, 6),
    valid_to: date | None = None,
    source: str = SOURCE_P45,
    recorded_by: str = "principal:payroll-admin-01",
    employee_id: str = "EMP-001",
) -> TaxCodePeriod:
    return TaxCodePeriod(
        employee_id=employee_id,
        code=code,
        valid_from=valid_from,
        valid_to=valid_to,
        source=source,
        recorded_by=recorded_by,
        recorded_at=RECORDED_AT,
        source_reference="test reference",
    )


# --- Acceptance: overlapping effective periods rejected ----------------------


def test_overlapping_periods_are_rejected() -> None:
    existing = [_period("1257L", date(2026, 4, 6), date(2026, 6, 30))]
    clash = _period("1100L", date(2026, 6, 15), None, source=SOURCE_P6_P9_NOTICE)
    with pytest.raises(TaxCodeOverlapError):
        check_new_period(existing, clash)


def test_back_to_back_periods_are_allowed() -> None:
    existing = [_period("1257L", date(2026, 4, 6), date(2026, 6, 30))]
    next_period = _period("1100L", date(2026, 7, 1), None, source=SOURCE_P6_P9_NOTICE)
    assert check_new_period(existing, next_period) is next_period


def test_an_open_ended_period_clashes_with_a_later_one() -> None:
    existing = [_period("1257L", date(2026, 9, 1), None)]
    earlier_open = _period("1100L", date(2026, 4, 6), None, source=SOURCE_MANUAL)
    with pytest.raises(TaxCodeOverlapError):
        check_new_period(existing, earlier_open)


def test_a_one_day_overlap_is_still_an_overlap() -> None:
    existing = [_period("1257L", date(2026, 4, 6), date(2026, 6, 30))]
    clash = _period("1100L", date(2026, 6, 30), None, source=SOURCE_MANUAL)
    with pytest.raises(TaxCodeOverlapError):
        check_new_period(existing, clash)


def test_periods_for_different_employees_never_clash() -> None:
    existing = [_period("1257L", date(2026, 4, 6), None, employee_id="EMP-001")]
    other = _period("BR", date(2026, 4, 6), None, employee_id="EMP-002", source=SOURCE_MANUAL)
    assert check_new_period(existing, other) is other


def test_find_overlaps_lists_every_clashing_pair() -> None:
    periods = [
        _period("1257L", date(2026, 4, 6), date(2026, 8, 31)),
        _period("1100L", date(2026, 7, 1), None, source=SOURCE_P6_P9_NOTICE),
        _period("BR", date(2026, 9, 1), None, source=SOURCE_MANUAL),
    ]
    pairs = find_overlaps(periods)
    assert [(a.code, b.code) for a, b in pairs] == [("1257L", "1100L"), ("1100L", "BR")]


# --- Acceptance: historical recalculation uses the historical code ----------


def test_a_june_run_keeps_the_june_code_after_a_july_change() -> None:
    history = [
        _period("1257L", date(2026, 4, 6), date(2026, 6, 30)),
        _period("1100L", date(2026, 7, 1), None, source=SOURCE_P6_P9_NOTICE),
    ]
    june_run = code_in_force(history, "EMP-001", date(2026, 6, 30))
    july_run = code_in_force(history, "EMP-001", date(2026, 7, 1))
    assert june_run.code == "1257L"
    assert july_run.code == "1100L"


def test_a_september_recalculation_of_a_june_run_still_uses_june() -> None:
    history = [
        _period("1257L", date(2026, 4, 6), date(2026, 6, 30)),
        _period("1100L", date(2026, 7, 1), None, source=SOURCE_P6_P9_NOTICE),
    ]
    assert code_in_force(history, "EMP-001", date(2026, 6, 15)).code == "1257L"


def test_no_code_on_the_pay_date_is_an_error_not_a_default() -> None:
    history = [_period("1257L", date(2026, 4, 6), None)]
    with pytest.raises(TaxCodeNotFoundError):
        code_in_force(history, "EMP-001", date(2026, 4, 5))


def test_a_pay_date_for_an_unknown_employee_is_an_error() -> None:
    with pytest.raises(TaxCodeNotFoundError):
        code_in_force([_period()], "EMP-999", date(2026, 5, 1))


def test_stored_history_that_breaks_the_overlap_rule_fails_loudly() -> None:
    corrupt = [
        _period("1257L", date(2026, 4, 6), None),
        _period("1100L", date(2026, 5, 1), None, source=SOURCE_MANUAL),
    ]
    with pytest.raises(TaxCodeOverlapError):
        code_in_force(corrupt, "EMP-001", date(2026, 5, 10))


# --- Acceptance: every change audited with source and acting principal ------


def test_every_change_has_an_audit_payload_with_source_and_principal() -> None:
    payload = audit_payload(
        _period("1100L", date(2026, 7, 1), None, source=SOURCE_P6_P9_NOTICE)
    )
    assert payload["event_type"] == EVENT_RECORDED
    assert payload["source"] == SOURCE_P6_P9_NOTICE
    assert payload["acting_principal"] == "principal:payroll-admin-01"
    assert payload["source_reference"] == "test reference"
    assert payload["valid_to"] is None


def test_a_change_with_no_acting_principal_is_refused() -> None:
    with pytest.raises(TaxCodeError, match="acting principal"):
        check_new_period([], _period(recorded_by="   "))


# --- Source and code validation ----------------------------------------------


@pytest.mark.parametrize("source", SOURCES)
def test_each_listed_source_is_accepted(source: str) -> None:
    assert check_new_period([], _period(source=source)).source == source


def test_an_unknown_source_is_refused() -> None:
    with pytest.raises(TaxCodeError, match="source"):
        check_new_period([], _period(source="EMAIL"))


def test_valid_to_before_valid_from_is_refused() -> None:
    with pytest.raises(TaxCodeError, match="valid_to"):
        check_new_period([], _period(valid_from=date(2026, 6, 1), valid_to=date(2026, 5, 1)))


@pytest.mark.parametrize(
    "code",
    ["1257L", "1100L", "1257M", "1257X", "0T", "BR", "D0", "D1", "NT", "K475"],
)
def test_recognised_tax_codes_are_accepted(code: str) -> None:
    assert validate_code(code) == code


@pytest.mark.parametrize("code", ["XYZ", "1257Q", "K12345", "", "12570"])
def test_unrecognised_tax_codes_are_refused(code: str) -> None:
    with pytest.raises(TaxCodeError):
        validate_code(code)


def test_codes_are_stored_upper_case() -> None:
    assert validate_code("1257l") == "1257L"


def test_the_code_pattern_matches_the_employee_schema() -> None:
    schema = (ROOT / "backend" / "app" / "schemas" / "employee.py").read_text(encoding="utf-8")
    schema_pattern = re.search(r'_TAX_CODE_RE = re\.compile\(\s*r"([^"]+)"', schema)
    assert schema_pattern is not None
    assert schema_pattern.group(1) == TAX_CODE_PATTERN.pattern


# --- Reference files ----------------------------------------------------------


def test_the_example_history_is_valid_under_the_rules() -> None:
    with EXAMPLE.open(encoding="utf-8", newline="") as handle:
        periods = [period_from_row(row) for row in csv.DictReader(handle)]
    assert len(periods) == 3
    assert find_overlaps(periods) == []


def test_the_example_history_resolves_the_documented_codes() -> None:
    with EXAMPLE.open(encoding="utf-8", newline="") as handle:
        periods = [period_from_row(row) for row in csv.DictReader(handle)]
    assert code_in_force(periods, "EMP-001", date(2026, 6, 30)).code == "1257L"
    assert code_in_force(periods, "EMP-001", date(2026, 7, 1)).code == "1100L"
    assert code_in_force(periods, "EMP-002", date(2026, 12, 1)).code == "BR"


def test_the_sources_csv_lists_exactly_the_sources_in_code() -> None:
    with SOURCES_CSV.open(encoding="utf-8", newline="") as handle:
        listed = [row["source_code"] for row in csv.DictReader(handle)]
    assert sorted(listed) == sorted(SOURCES)
