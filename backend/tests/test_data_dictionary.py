"""The data dictionary matches the models (SNOV-360).

``docs/handbook/data-dictionary.md`` is maintained by hand, so these tests stop
it drifting from ``app/models/``. A new table with no row in §1 and no section in
§3 fails here, as does a documented table that no longer exists, and a
``tenant_id`` column the doc does not admit to.
"""
from __future__ import annotations

import re
from pathlib import Path

import app.models  # noqa: F401  # registers every model on Base.metadata
from app.models.base import Base

DOC = Path(__file__).resolve().parents[2] / "docs" / "handbook" / "data-dictionary.md"
TABLE_NAME = re.compile(r"`([a-z_]+)`")


def _doc_text() -> str:
    return DOC.read_text(encoding="utf-8")


def _section_one_rows() -> list[tuple[str, set[str], str]]:
    """Each §1 category row as (category, tables named, tenant_id column cell)."""
    section = _doc_text().split("## 1. Tenancy rule", 1)[1].split("## 2.", 1)[0]
    rows: list[tuple[str, set[str], str]] = []
    for line in section.splitlines():
        if not line.startswith("| **"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        tables = set(TABLE_NAME.findall(cells[1])) - {"id"}  # `id` is a key name, not a table
        rows.append((cells[0], tables, cells[2]))
    return rows


def _documented_tables() -> set[str]:
    return {table for _, tables, _ in _section_one_rows() for table in tables}


def _metadata_tables() -> set[str]:
    return set(Base.metadata.tables)


def test_every_model_table_is_in_the_tenancy_rule() -> None:
    missing = _metadata_tables() - _documented_tables()
    assert not missing, f"tables with no row in data-dictionary §1: {sorted(missing)}"


def test_no_documented_table_is_stale() -> None:
    stale = _documented_tables() - _metadata_tables()
    assert not stale, f"data-dictionary lists tables that no model defines: {sorted(stale)}"


def test_every_table_has_a_column_section() -> None:
    text = _doc_text()
    missing = [t for t in sorted(_metadata_tables()) if f"### `{t}`" not in text]
    assert not missing, f"no §3 section for: {missing}"


def test_tenant_id_column_matches_the_documented_category() -> None:
    documented_with_column = {
        table
        for _, tables, tenant_cell in _section_one_rows()
        if tenant_cell.startswith("Yes")
        for table in tables
    } - {"tenants"}  # tenants is keyed by its own id, not by a tenant_id column
    actual_with_column = {
        name for name, table in Base.metadata.tables.items() if "tenant_id" in table.columns
    }
    assert documented_with_column == actual_with_column, (
        f"documented tenant_id columns {sorted(documented_with_column)} "
        f"!= model tenant_id columns {sorted(actual_with_column)}"
    )


def test_tenants_is_not_given_a_tenant_id_column() -> None:
    assert "tenant_id" not in Base.metadata.tables["tenants"].columns
