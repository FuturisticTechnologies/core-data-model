"""Data classification register and relationship diagram stay true to the models (SNOV-360).

``docs/handbook/data-classification.csv`` and ``docs/handbook/data-erd.md`` are
written by hand. These tests stop them drifting from ``app/models/``: a register
row naming a column that no longer exists, a sensitive column that was never
classified, or a foreign key missing from the diagram all fail here.
"""
from __future__ import annotations

import csv
import re
from pathlib import Path

import app.models  # noqa: F401  # registers every model on Base.metadata
from app.models.base import Base

ROOT = Path(__file__).resolve().parents[2]
REGISTER = ROOT / "docs" / "handbook" / "data-classification.csv"
ERD = ROOT / "docs" / "handbook" / "data-erd.md"

ALLOWED_CLASSIFICATIONS = {
    "Personal",
    "Personal - high-risk",
    "Personal - confidential",
    "Personal (identifier)",
    "Personal (tax)",
    "Personal (IP address)",
    "Credential",
    "Access control",
    "Mixed",
    "Mixed - may hold personal data",
    "Business confidential",
}

# Columns that hold personal, credential or confidential data. Adding one to a
# model without classifying it here is a deliberate failure.
SENSITIVE_COLUMNS = {
    ("employees", "national_insurance_number"),
    ("employees", "email"),
    ("employees", "first_name"),
    ("employees", "last_name"),
    ("employees", "job_title"),
    ("employees", "employment_start_date"),
    ("employees", "employee_number"),
    ("employees", "tax_code"),
    ("employment_contracts", "annual_salary"),
    ("employment_contracts", "weekly_hours"),
    ("users", "email"),
    ("users", "full_name"),
    ("users", "hashed_password"),
    ("audit_logs", "actor_user_id"),
    ("audit_logs", "actor_ip"),
    ("audit_logs", "payload"),
    ("idempotency_keys", "response_body"),
    ("tenants", "paye_reference"),
    ("tenants", "accounts_office_reference"),
}

FK_LINE = re.compile(r'^\s+(\w+) \|\|--o\{ (\w+) : "')


def _register() -> list[dict[str, str]]:
    with REGISTER.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _model_columns() -> set[tuple[str, str]]:
    return {
        (table.name, column.name)
        for table in Base.metadata.tables.values()
        for column in table.columns
    }


def test_every_register_row_names_a_real_column() -> None:
    missing = [
        (row["table"], row["column"])
        for row in _register()
        if (row["table"], row["column"]) not in _model_columns()
    ]
    assert not missing, f"register rows for columns that no model defines: {missing}"


def test_every_sensitive_column_is_classified() -> None:
    classified = {(row["table"], row["column"]) for row in _register()}
    unclassified = sorted(SENSITIVE_COLUMNS - classified)
    assert not unclassified, f"sensitive columns with no register row: {unclassified}"


def test_classifications_use_the_agreed_vocabulary() -> None:
    unknown = {
        row["classification"] for row in _register()
    } - ALLOWED_CLASSIFICATIONS
    assert not unknown, f"classification values not in the agreed list: {sorted(unknown)}"


def test_personal_and_credential_rows_say_how_long_they_are_kept() -> None:
    for row in _register():
        if row["classification"].startswith(("Personal", "Credential", "Mixed")):
            assert row["retention"].strip(), f"{row['table']}.{row['column']} has no retention"
            assert row["handling"].strip(), f"{row['table']}.{row['column']} has no handling"


def test_open_questions_are_a_yes_or_no() -> None:
    for row in _register():
        assert row["open_question"] in {"yes", "no"}, row


def test_erd_lists_exactly_the_foreign_keys_in_the_models() -> None:
    model_edges = {
        (fk.column.table.name, table.name)
        for table in Base.metadata.tables.values()
        for fk in table.foreign_keys
    }
    erd_edges = {
        (match.group(1), match.group(2))
        for line in ERD.read_text(encoding="utf-8").splitlines()
        if (match := FK_LINE.match(line))
    }
    assert erd_edges == model_edges, (
        f"missing from ERD: {sorted(model_edges - erd_edges)}; "
        f"in ERD but not in models: {sorted(erd_edges - model_edges)}"
    )
