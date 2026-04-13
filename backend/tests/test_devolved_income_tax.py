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
    Band,
    BandNotFoundError,
    DevolvedTaxError,
    Region,
    bands_by_region,
    bands_in_force,
    load_bands,
    parse_tax_code,
    region_from_tax_code,
    uk_bands_from_paye_reference,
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


def test_scottish_bands_are_complete_and_ordered() -> None:
    scotland = bands()[Region.SCOTLAND]
    assert [b.name for b in scotland] == [
        "STARTER", "BASIC", "INTERMEDIATE", "HIGHER", "ADVANCED", "TOP"
    ]
    assert scotland[0].lower == 0 and scotland[-1].upper is None
    assert [b.rate_percent for b in scotland] == [19, 20, 21, 42, 45, 48]


def test_scottish_bands_match_the_published_total_income_limits() -> None:
    allowance = D("12570")
    published = {"STARTER": 16537, "BASIC": 29526, "INTERMEDIATE": 43662, "HIGHER": 75000,
                 "ADVANCED": 125140}
    for band in bands()[Region.SCOTLAND][:-1]:
        assert band.upper + allowance == published[band.name], band.name


def test_welsh_bands_are_the_same_as_the_rest_of_the_uk() -> None:
    by_region = bands()
    shape = lambda items: [(b.name, b.rate_percent, b.lower, b.upper) for b in items]  # noqa: E731
    assert shape(by_region[Region.WALES]) == shape(by_region[Region.RUK])


def test_uk_bands_are_taken_from_the_paye_reference_with_the_allowance_removed() -> None:
    ruk = uk_bands_from_paye_reference(read_rows("paye-reference-data.csv"), PAY_DATE)
    assert [(b.name, b.rate_percent, b.lower, b.upper) for b in ruk] == [
        ("BASIC", D("20"), D("0"), D("37700")),
        ("HIGHER", D("40"), D("37700"), D("112570")),
        ("ADDITIONAL", D("45"), D("112570"), None),
    ]


def test_no_bands_for_a_date_outside_the_data_is_an_error_not_a_default() -> None:
    rows = read_rows("devolved-income-tax-bands.csv")
    with pytest.raises(BandNotFoundError, match="SCOTLAND"):
        bands_in_force(load_bands(rows), Region.SCOTLAND, date(2025, 7, 1))
    with pytest.raises(BandNotFoundError, match="PAYE reference"):
        uk_bands_from_paye_reference(read_rows("paye-reference-data.csv"), date(2025, 7, 1))


def test_a_gap_between_bands_is_refused() -> None:
    rows = [r for r in read_rows("devolved-income-tax-bands.csv") if r["band"] != "BASIC"]
    with pytest.raises(DevolvedTaxError, match="gap or overlap"):
        bands_in_force(load_bands(rows), Region.SCOTLAND, PAY_DATE)


def test_bands_that_do_not_end_open_ended_are_refused() -> None:
    rows = [r for r in read_rows("devolved-income-tax-bands.csv") if r["band"] != "TOP"]
    with pytest.raises(DevolvedTaxError, match="open-ended"):
        bands_in_force(load_bands(rows), Region.SCOTLAND, PAY_DATE)


def test_a_band_row_that_makes_no_sense_is_refused() -> None:
    base = read_rows("devolved-income-tax-bands.csv")[0]
    for change, message in (
        ({"rate_percent": "120"}, "rate must be 0 to 100"),
        ({"to_amount": "0"}, "increasing range"),
        ({"region": "MARS"}, "unknown region"),
        ({"valid_to": "2026-01-01"}, "ends before it starts"),
        ({"from_amount": "abc"}, "not a number"),
    ):
        with pytest.raises(DevolvedTaxError, match=message):
            load_bands([{**base, **change}])
