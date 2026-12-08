"""Shared finance export formatting (SNOV-446)."""
from __future__ import annotations

from decimal import Decimal

import pytest
from app.core.report_export import csv_bytes, fixed


def test_fixed_is_two_places() -> None:
    assert fixed(Decimal("5")) == "5.00"
    assert fixed(Decimal("1234567.1")) == "1234567.10"


def test_fixed_rounds_half_up_and_keeps_the_sign() -> None:
    assert fixed(Decimal("0.125")) == "0.13"
    assert fixed(Decimal("-0.125")) == "-0.13"
    assert fixed(Decimal("-25")) == "-25.00"


def test_fixed_is_empty_for_none_not_zero() -> None:
    assert fixed(None) == ""


def test_csv_is_utf8_with_bom_and_quotes_every_field() -> None:
    data = csv_bytes(("a", "b"), [{"a": "1", "b": "x,y"}])
    assert data.startswith(b"\xef\xbb\xbf")
    assert data.decode("utf-8-sig") == '"a","b"\n"1","x,y"\n'


def test_csv_leaves_a_missing_column_empty() -> None:
    assert csv_bytes(("a", "b"), [{"a": "1"}]).decode("utf-8-sig") == '"a","b"\n"1",""\n'


def test_csv_refuses_a_key_that_is_not_a_column() -> None:
    with pytest.raises(ValueError, match="not in fieldnames"):
        csv_bytes(("a",), [{"a": "1", "typo": "2"}])


def test_csv_keeps_non_ascii_text() -> None:
    data = csv_bytes(("name",), [{"name": "Zoë Ó Briain"}])
    assert "Zoë Ó Briain" in data.decode("utf-8-sig")
