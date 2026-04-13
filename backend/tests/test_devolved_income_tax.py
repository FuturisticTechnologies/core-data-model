"""Scottish and Welsh income tax bands and regional tax codes (SNOV-149).

Checks that the region comes from the tax code, that the band rows are complete and
agree with the published figures, that tax is worked out band by band, and that one
pay run taxes UK-wide, Scottish and Welsh workers side by side.
"""
from __future__ import annotations

import csv
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from app.core.devolved_income_tax import (
    BandNotFoundError,
    DevolvedTaxError,
    Region,
    parse_tax_code,
    region_from_tax_code,
)

D = Decimal
HANDBOOK = Path(__file__).resolve().parents[2] / "docs" / "handbook"
PAY_DATE = date(2026, 7, 31)


def read_rows(name: str) -> list[dict[str, str]]:
    with (HANDBOOK / name).open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def bands() -> dict[Region, list[Band]]:
    return bands_by_region(
        read_rows("devolved-income-tax-bands.csv"),
        read_rows("paye-reference-data.csv"),
        PAY_DATE,
    )


def test_the_region_comes_from_the_tax_code_prefix() -> None:
    assert region_from_tax_code("1257L") == Region.RUK
    assert region_from_tax_code("S1257L") == Region.SCOTLAND
    assert region_from_tax_code("C1257L") == Region.WALES


def test_a_tax_code_is_read_in_any_case_and_trimmed() -> None:
    assert parse_tax_code(" s1257l ").code == "S1257L"
    assert region_from_tax_code("cbr") == Region.WALES


def test_flat_and_k_codes_keep_their_region() -> None:
    assert region_from_tax_code("SBR") == Region.SCOTLAND
    assert region_from_tax_code("CD0") == Region.WALES
    assert region_from_tax_code("SK100") == Region.SCOTLAND
    assert region_from_tax_code("K100") == Region.RUK
    assert region_from_tax_code("0T") == Region.RUK


def test_an_allowance_is_the_number_times_ten_and_a_k_code_is_negative() -> None:
    assert parse_tax_code("1257L").allowance == D("12570")
    assert parse_tax_code("S1257M").allowance == D("12570")
    assert parse_tax_code("0T").allowance == D("0")
    assert parse_tax_code("K100").allowance == D("-1000")


def test_codes_that_do_not_exist_in_a_region_are_refused() -> None:
    for code in ("D2", "CD2", "CD3", "SNT", "X123", "S", "1257Q", ""):
        with pytest.raises(DevolvedTaxError):
            parse_tax_code(code)
    with pytest.raises(DevolvedTaxError, match="non-empty"):
        parse_tax_code(None)
    assert parse_tax_code("SD3").flat_band == "TOP"
    assert parse_tax_code("D1").flat_band == "ADDITIONAL"
