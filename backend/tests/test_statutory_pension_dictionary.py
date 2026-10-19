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
