"""The generated column export matches the models (SNOV-360).

``docs/handbook/data-dictionary-columns.csv`` is produced by
``scripts/generate_data_dictionary.py``. This test fails when a model changes
without the export being regenerated, so the CSV can't go stale unnoticed.
"""
from __future__ import annotations

import csv
import importlib.util
from pathlib import Path

import app.models  # noqa: F401  # registers every model on Base.metadata
from app.models.base import Base

ROOT = Path(__file__).resolve().parents[2]
GENERATOR = ROOT / "scripts" / "generate_data_dictionary.py"
EXPORT = ROOT / "docs" / "handbook" / "data-dictionary-columns.csv"


def _generator():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location("generate_data_dictionary", GENERATOR)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_column_export_is_up_to_date_with_the_models() -> None:
    expected = _generator().render()
    actual = EXPORT.read_text(encoding="utf-8")
    assert actual == expected, (
        "data-dictionary-columns.csv is stale: run `python scripts/generate_data_dictionary.py`"
    )


def test_column_export_has_one_row_per_model_column() -> None:
    with EXPORT.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    model_columns = sum(len(table.columns) for table in Base.metadata.tables.values())
    assert len(rows) == model_columns


def test_tenant_id_column_flag_matches_the_models() -> None:
    with EXPORT.open(encoding="utf-8", newline="") as handle:
        flagged = {
            (row["table"], row["column"]) for row in csv.DictReader(handle)
            if row["tenant_id_column"] == "yes"
        }
    actual = {
        (table.name, "tenant_id")
        for table in Base.metadata.tables.values()
        if "tenant_id" in table.columns
    }
    assert flagged == actual
