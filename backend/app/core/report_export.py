"""Shared formatting for finance exports (SNOV-446).

The finance team opens these files in Excel, so every export follows the same
rules, set out for the pay run reconciliation export (SNOV-363, section 6):

* UTF-8 **with a byte-order mark**, so Excel does not mangle non-ASCII text;
* comma delimiter, every field quoted, so codes and hashes are not reinterpreted;
* LF line terminator;
* money with two decimal places, no thousands separator, no currency symbol;
* an empty string for a cell that does not apply, never ``0`` or ``NULL``.

Money is always passed in as a ``Decimal``; ``fixed`` never touches a float.
"""
from __future__ import annotations

import csv
import io
from collections.abc import Iterable, Mapping, Sequence
from decimal import ROUND_HALF_UP, Decimal

from app.core.pay_run_ni_totals import PENNY


def fixed(value: Decimal | None) -> str:
    """Two-place text for a money amount, or an empty string for ``None``."""
    if value is None:
        return ""
    return f"{value.quantize(PENNY, rounding=ROUND_HALF_UP):.2f}"


def csv_bytes(columns: Sequence[str], rows: Iterable[Mapping[str, str]]) -> bytes:
    """Render rows as the finance CSV: header, then one line per row, as UTF-8 with BOM.

    A row key that is not a column is an error, so a misspelt column name cannot
    silently drop a figure. A column a row does not give is written empty.
    """
    buffer = io.StringIO()
    writer = csv.DictWriter(
        buffer,
        fieldnames=list(columns),
        quoting=csv.QUOTE_ALL,
        lineterminator="\n",
        restval="",
    )
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8-sig")
