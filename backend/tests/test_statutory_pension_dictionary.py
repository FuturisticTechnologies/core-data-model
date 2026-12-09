"""Statutory pay and pension tables in the data dictionary (SNOV-447).

``docs/handbook/data-dictionary.md`` section 6 covers the M8 statutory payment and
M9 pension tables. Most of them are planned rather than modelled, so these tests
keep the page honest in both directions: a table that lands in the schema must be
in the coverage table with its tenancy category, and a table the page says is
only planned must not already be in the schema.
"""
from __future__ import annotations

import csv
import re
from pathlib import Path

import app.models  # noqa: F401  # registers every model on Base.metadata
from app.models.base import Base

ROOT = Path(__file__).resolve().parents[2]
DICTIONARY = ROOT / "docs" / "handbook" / "data-dictionary.md"
REGISTER = ROOT / "docs" / "handbook" / "statutory-pension-data-classification.csv"
MIGRATION = (
    ROOT / "backend" / "app" / "db" / "migrations" / "versions"
    / "20261202_0003_statutory_reference_data.py"
)
QUALITY_SQL = ROOT / "docs" / "handbook" / "statutory-payment-data-quality.sql"

CATEGORIES = {"Global catalog", "Identity", "Tenant-scoped"}
PREFIXES = ("statutory_", "eligibility_", "pension_")


def _doc() -> str:
    return DICTIONARY.read_text(encoding="utf-8")


def _statutory_reference_section() -> str:
    return _doc().split("### `statutory_reference_values`", 1)[1].split("\n### `", 1)[0]


def test_statutory_reference_values_section_names_every_constraint_and_index() -> None:
    table = Base.metadata.tables["statutory_reference_values"]
    names = {c.name for c in table.constraints if c.name} | {i.name for i in table.indexes}
    section = _statutory_reference_section()
    missing = sorted(name for name in names if name not in section)
    assert not missing, f"constraints or indexes not in the dictionary: {missing}"


def test_the_overlap_exclusion_is_documented_and_comes_from_the_migration() -> None:
    name = "ex_statutory_reference_values_no_overlap"
    assert name in _statutory_reference_section()
    assert name in MIGRATION.read_text(encoding="utf-8")
    table = Base.metadata.tables["statutory_reference_values"]
    assert name not in {c.name for c in table.constraints}, (
        "the exclusion constraint is now in the model: update the dictionary's note that "
        "it is migration-only"
    )


def _coverage_rows() -> list[dict[str, str]]:
    section = _doc().split("### 6.1", 1)[1].split("### 6.2", 1)[0]
    rows: list[dict[str, str]] = []
    for line in section.splitlines():
        if not line.startswith("| `"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        rows.append(
            {
                "table": cells[0].strip("`"),
                "status": cells[2],
                "category": cells[3],
                "tenant_id": cells[4],
                "rls": cells[5],
            }
        )
    return rows


def _in_schema() -> set[str]:
    return set(Base.metadata.tables)


def test_every_statutory_or_pension_table_in_the_schema_is_in_the_coverage_table() -> None:
    documented = {r["table"] for r in _coverage_rows() if r["status"] == "In schema"}
    actual = {name for name in _in_schema() if name.startswith(PREFIXES)}
    assert actual == documented, (
        f"schema has {sorted(actual)}, coverage table says {sorted(documented)}"
    )


def test_a_table_marked_planned_is_not_yet_in_the_schema() -> None:
    landed = [
        r["table"]
        for r in _coverage_rows()
        if r["status"].startswith("Planned") and r["table"] in _in_schema()
    ]
    assert not landed, f"tables now in the schema but marked Planned: {landed}"


def test_every_row_states_one_of_the_three_tenancy_categories() -> None:
    bad = [r["table"] for r in _coverage_rows() if r["category"] not in CATEGORIES]
    assert not bad, f"rows with no valid tenancy category: {bad}"


def test_tenant_id_column_matches_the_category_for_tables_in_the_schema() -> None:
    for row in _coverage_rows():
        if row["status"] != "In schema":
            continue
        has_column = "tenant_id" in Base.metadata.tables[row["table"]].columns
        assert (row["tenant_id"] == "Yes") == has_column, row["table"]
        assert (row["category"] == "Tenant-scoped") == has_column, row["table"]


def test_planned_statutory_and_pension_tables_are_tenant_scoped_with_rls() -> None:
    for row in _coverage_rows():
        if row["status"].startswith("Planned"):
            assert row["category"] == "Tenant-scoped", row["table"]
            assert row["tenant_id"] == "Yes" and row["rls"] == "Yes", row["table"]


def test_the_rate_table_is_a_global_catalog_without_a_tenant_column() -> None:
    row = next(r for r in _coverage_rows() if r["table"] == "statutory_reference_values")
    assert row["category"] == "Global catalog"
    assert "tenant_id" not in Base.metadata.tables["statutory_reference_values"].columns


def test_every_planned_table_has_a_column_section_with_its_tenant_column() -> None:
    text = _doc()
    for row in _coverage_rows():
        if not row["status"].startswith("Planned"):
            continue
        marker = f"### `{row['table']}`"
        assert marker in text, f"no column section for {row['table']}"
        section = text.split(marker, 1)[1].split("\n### ", 1)[0]
        assert "`tenant_id`" in section, f"{row['table']} section has no tenant_id row"


# Earnings and absence columns that must never go unclassified once their tables exist.
REQUIRED = {
    ("statutory_payments", "amount"),
    ("statutory_payments", "scheme"),
    ("statutory_payments", "weeks"),
    ("statutory_payments", "period_date"),
    ("eligibility_assessments", "scheme"),
    ("pension_contributions", "employee_amount"),
    ("pension_contributions", "employer_amount"),
}

VOCABULARY = {
    "Access control",
    "Business confidential",
    "Personal",
    "Personal (identifier)",
    "Personal - confidential",
    "Special category (health-related absence)",
}


def _register() -> list[dict[str, str]]:
    with REGISTER.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def test_earnings_and_absence_columns_are_all_classified() -> None:
    classified = {(r["table"], r["column"]) for r in _register()}
    assert not REQUIRED - classified, f"unclassified: {sorted(REQUIRED - classified)}"


def test_register_uses_the_agreed_classifications() -> None:
    unknown = {r["classification"] for r in _register()} - VOCABULARY
    assert not unknown, f"classifications not in the agreed list: {sorted(unknown)}"


def test_absence_columns_are_special_category_and_earnings_are_confidential() -> None:
    by_column = {(r["table"], r["column"]): r["classification"] for r in _register()}
    for key in (("statutory_payments", "scheme"), ("statutory_payments", "weeks")):
        assert by_column[key] == "Special category (health-related absence)"
    assert by_column[("statutory_payments", "amount")] == "Personal - confidential"


def test_every_personal_or_special_row_says_how_long_it_is_kept() -> None:
    for row in _register():
        if row["classification"].startswith(("Personal", "Special")):
            assert row["retention"].strip(), f"{row['table']}.{row['column']} has no retention"


def test_register_has_one_row_per_column() -> None:
    keys = [(r["table"], r["column"]) for r in _register()]
    assert len(keys) == len(set(keys))


def test_register_tables_are_the_planned_tables_in_the_coverage_table() -> None:
    planned = {r["table"] for r in _coverage_rows() if r["status"].startswith("Planned")}
    unknown = {r["table"] for r in _register()} - planned
    assert not unknown, f"register rows for tables that are not planned in §6.1: {sorted(unknown)}"
    assert {r["status"] for r in _register()} == {"planned"}


def test_the_data_quality_sql_uses_only_tables_the_dictionary_lists() -> None:
    listed = {r["table"] for r in _coverage_rows()}
    sql = QUALITY_SQL.read_text(encoding="utf-8")
    used = set(re.findall(r"\b(?:FROM|JOIN) ((?:statutory|eligibility)_\w+)", sql))
    assert used, "no statutory tables found in the data quality SQL"
    assert used <= listed, f"data quality SQL uses tables not in §6.1: {sorted(used - listed)}"
