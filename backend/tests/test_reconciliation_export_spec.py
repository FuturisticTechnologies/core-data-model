"""Pay run reconciliation export specification (SNOV-363).

The specification is documentation, so these tests keep it honest. They check
that the column list in the spec, the columns file and the worked example agree,
that the example ties back to the penny, and that the decisions in the ticket
(employer NI placement, the control row, the BOM, the failing export) are still
written down. The example is also run through the same tie-back rule the
export must apply, including a negative case, so the rule itself is tested.
"""
from __future__ import annotations

import csv
import re
from decimal import Decimal
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SPEC = ROOT / "docs" / "handbook" / "reconciliation-export.md"
COLUMNS = ROOT / "docs" / "handbook" / "reconciliation-export-columns.csv"
EXAMPLE = ROOT / "docs" / "handbook" / "reconciliation-export-example.csv"

MONEY_COLUMNS = (
    "gross_pay",
    "total_deductions",
    "net_pay",
    "employer_ni",
    "stored_gross_pay",
    "stored_total_deductions",
    "stored_net_pay",
)
CONTROL_ONLY = (
    "employee_count",
    "stored_gross_pay",
    "stored_total_deductions",
    "stored_net_pay",
    "stored_employee_count",
    "tie_back",
)
EMPLOYEE_ONLY_BLANK_ON_CONTROL = ("employee_number", "employee_name")
MONEY = re.compile(r"^-?\d+\.\d{2}$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")


def _read_rows(path: Path) -> list[list[str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.reader(handle))


def _example_dicts() -> list[dict[str, str]]:
    rows = _read_rows(EXAMPLE)
    header, body = rows[0], rows[1:]
    return [dict(zip(header, row, strict=True)) for row in body]


def _tie_back(rows: list[dict[str, str]]) -> list[str]:
    """The rule the export must apply. Returns each disagreeing column name."""
    employees = [r for r in rows if r["row_type"] == "employee"]
    control = next(r for r in rows if r["row_type"] == "control")
    failures: list[str] = []
    pairs = {
        "gross_pay": "stored_gross_pay",
        "total_deductions": "stored_total_deductions",
        "net_pay": "stored_net_pay",
    }
    for summed, stored in pairs.items():
        total = sum((Decimal(r[summed]) for r in employees), Decimal("0.00"))
        if total != Decimal(control[summed]) or total != Decimal(control[stored]):
            failures.append(summed)
    if len(employees) != int(control["employee_count"]):
        failures.append("employee_count")
    if len(employees) != int(control["stored_employee_count"]):
        failures.append("stored_employee_count")
    return failures


def test_columns_file_lists_twenty_columns_in_order() -> None:
    rows = _read_rows(COLUMNS)
    body = rows[1:]
    assert [int(r[0]) for r in body] == list(range(1, 21))


def test_columns_file_matches_the_example_header() -> None:
    columns = [r[1] for r in _read_rows(COLUMNS)[1:]]
    assert columns == _read_rows(EXAMPLE)[0]


def test_spec_column_table_matches_the_columns_file() -> None:
    text = SPEC.read_text(encoding="utf-8")
    spec_columns = re.findall(r"^\| \d+ \| `([a-z_]+)` \|", text, re.M)
    assert spec_columns == [r[1] for r in _read_rows(COLUMNS)[1:]]


def test_employer_ni_sits_after_net_pay_and_outside_the_deductions() -> None:
    columns = _read_rows(EXAMPLE)[0]
    assert columns.index("employer_ni") == columns.index("net_pay") + 1
    assert columns.index("employer_ni") > columns.index("total_deductions")


def test_every_row_has_the_full_column_count() -> None:
    rows = _read_rows(EXAMPLE)
    assert all(len(row) == 20 for row in rows)


def test_control_only_cells_are_empty_on_employee_rows() -> None:
    for row in _example_dicts():
        if row["row_type"] != "employee":
            continue
        for column in CONTROL_ONLY:
            assert row[column] == "", f"{row['employee_number']} has {column}"


def test_employee_identity_is_empty_on_the_control_row() -> None:
    control = next(r for r in _example_dicts() if r["row_type"] == "control")
    for column in EMPLOYEE_ONLY_BLANK_ON_CONTROL:
        assert control[column] == ""


def test_money_is_two_decimal_places_with_no_separators() -> None:
    for row in _example_dicts():
        for column in MONEY_COLUMNS:
            if row[column]:
                assert MONEY.match(row[column]), f"{column}={row[column]!r}"


def test_each_employee_line_obeys_its_own_arithmetic() -> None:
    for row in _example_dicts():
        if row["row_type"] != "employee":
            continue
        gross = Decimal(row["gross_pay"])
        deductions = Decimal(row["total_deductions"])
        assert gross - deductions == Decimal(row["net_pay"]), row["employee_number"]


def test_the_example_ties_back_to_the_penny() -> None:
    assert _tie_back(_example_dicts()) == []


def test_the_example_control_row_says_pass() -> None:
    control = next(r for r in _example_dicts() if r["row_type"] == "control")
    assert control["tie_back"] == "PASS"


def test_a_mismatched_control_row_fails_the_tie_back() -> None:
    rows = _example_dicts()
    control = next(r for r in rows if r["row_type"] == "control")
    control["stored_net_pay"] = "3529.51"  # one penny out
    assert _tie_back(rows) == ["net_pay"]


def test_a_missing_employee_row_fails_the_count_check() -> None:
    rows = [r for r in _example_dicts() if r["employee_number"] != "EMP-002"]
    assert "employee_count" in _tie_back(rows)


def test_every_row_carries_the_same_ledger_hash() -> None:
    hashes = {row["ledger_entry_hash"] for row in _example_dicts()}
    assert len(hashes) == 1
    assert HEX64.match(next(iter(hashes)))


def test_example_pay_run_id_is_the_same_on_every_row() -> None:
    assert len({row["pay_run_id"] for row in _example_dicts()}) == 1


def test_spec_states_the_formatting_and_failure_rules() -> None:
    text = SPEC.read_text(encoding="utf-8")
    assert "byte-order mark" in text
    assert "no file is produced" in text
    assert "One row per employee per pay run, plus one control row." in text


@pytest.mark.parametrize("path", [COLUMNS, EXAMPLE, SPEC])
def test_reference_files_are_utf8(path: Path) -> None:
    path.read_bytes().decode("utf-8")
