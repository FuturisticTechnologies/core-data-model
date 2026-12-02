"""Generate the column-level export of the data dictionary (SNOV-360).

Reads ``backend/app/models/`` and writes one row per column to
``docs/handbook/data-dictionary-columns.csv``. Types are rendered with the
Postgres dialect so they match what the database actually holds.

Usage:
    python scripts/generate_data_dictionary.py          # rewrite the CSV
    python scripts/generate_data_dictionary.py --check  # exit 1 if it is stale

The CSV is the machine-readable companion to ``data-dictionary.md``. The Markdown
page is still written by hand; the CSV is never edited by hand.
"""
from __future__ import annotations

import csv
import io
import sys
from pathlib import Path

from sqlalchemy import UniqueConstraint
from sqlalchemy.dialects import postgresql

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "docs" / "handbook" / "data-dictionary-columns.csv"

HEADER = [
    "table",
    "column",
    "type",
    "nullable",
    "primary_key",
    "foreign_key",
    "default",
    "indexed",
    "unique_with",
    "tenant_id_column",
]


def _load_metadata():  # type: ignore[no-untyped-def]
    sys.path.insert(0, str(ROOT / "backend"))
    import app.models  # noqa: F401  # registers every model on Base.metadata
    from app.models.base import Base

    return Base.metadata


def _default_text(column) -> str:  # type: ignore[no-untyped-def]
    if column.default is not None:
        arg = getattr(column.default, "arg", None)
        if callable(arg):
            return "generated (application-side)"
        return "" if arg is None else str(arg)
    if column.server_default is not None:
        arg = column.server_default.arg
        return getattr(arg, "text", str(arg))
    return ""


def _rows() -> list[list[str]]:
    metadata = _load_metadata()
    dialect = postgresql.dialect()
    rows: list[list[str]] = []
    for table in sorted(metadata.tables.values(), key=lambda t: t.name):
        indexed_columns = {c.name for index in table.indexes for c in index.columns}
        unique_sets = [
            [c.name for c in constraint.columns]
            for constraint in table.constraints
            if isinstance(constraint, UniqueConstraint)
        ]
        for column in table.columns:
            foreign = sorted(fk.target_fullname for fk in column.foreign_keys)
            unique_with = sorted(
                {
                    other
                    for cols in unique_sets
                    if column.name in cols
                    for other in cols
                    if other != column.name
                }
            )
            rows.append(
                [
                    table.name,
                    column.name,
                    column.type.compile(dialect=dialect),
                    "yes" if column.nullable else "no",
                    "yes" if column.primary_key else "no",
                    ", ".join(foreign),
                    _default_text(column),
                    "yes" if column.name in indexed_columns or column.index else "no",
                    ", ".join(unique_with),
                    "yes" if column.name == "tenant_id" else "no",
                ]
            )
    return rows


def render() -> str:
    """The CSV text, byte for byte what would be written to disk."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(HEADER)
    writer.writerows(_rows())
    return buffer.getvalue()


def main(argv: list[str]) -> int:
    text = render()
    if "--check" in argv:
        current = OUTPUT.read_text(encoding="utf-8") if OUTPUT.exists() else ""
        if current != text:
            print(f"{OUTPUT} is stale: run scripts/generate_data_dictionary.py", file=sys.stderr)
            return 1
        print(f"{OUTPUT} is up to date")
        return 0
    OUTPUT.write_text(text, encoding="utf-8")
    print(f"wrote {OUTPUT} ({len(text.splitlines()) - 1} columns)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
