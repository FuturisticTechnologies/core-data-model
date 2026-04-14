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
    EXPORT_COLUMNS,
    Band,
    BandNotFoundError,
    DevolvedTaxError,
    Region,
    WorkerPay,
    annual_tax,
    bands_by_region,
    bands_in_force,
    export_csv,
    load_bands,
    parse_tax_code,
    period_tax,
    region_from_tax_code,
    run_income_tax,
    run_rows,
    tax_on_taxable_income,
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


def pay_tax(pay: str, code: str, region: Region | None = None, periods: int = 12) -> D:
    parsed = parse_tax_code(code)
    return period_tax(D(pay), periods, parsed, bands()[region or parsed.region])


def test_tax_is_charged_band_by_band() -> None:
    scotland = bands()[Region.SCOTLAND]
    # 3,967 at 19% + 12,989 at 20% + 474 at 21%
    assert tax_on_taxable_income(D("17430"), scotland) == D("3451.07")
    assert tax_on_taxable_income(D("0"), scotland) == D("0")
    assert tax_on_taxable_income(D("-5"), scotland) == D("0")


def test_the_same_pay_is_taxed_differently_in_scotland() -> None:
    assert pay_tax("2500", "1257L") == D("290.50")
    assert pay_tax("2500", "C1257L") == D("290.50")
    assert pay_tax("2500", "S1257L") == D("287.59")


def test_scottish_higher_pay_uses_the_intermediate_and_higher_bands() -> None:
    assert pay_tax("5000", "S1257L") == D("1098.50")
    assert pay_tax("5000", "1257L") == D("952.67")


def test_flat_codes_tax_all_pay_at_one_band_rate() -> None:
    assert pay_tax("1000", "BR") == D("200.00")
    assert pay_tax("1000", "SBR") == D("200.00")
    assert pay_tax("1000", "D0") == D("400.00")
    assert pay_tax("1000", "SD0") == D("210.00")
    assert pay_tax("1000", "SD1") == D("420.00")
    assert pay_tax("1000", "SD3") == D("480.00")


def test_zero_allowance_k_and_no_tax_codes() -> None:
    assert pay_tax("1000", "0T") == D("200.00")
    assert pay_tax("1000", "S0T") == D("196.69")
    assert pay_tax("1000", "K100") == D("216.67")
    assert pay_tax("1000", "NT") == D("0.00")


def test_pay_below_the_allowance_pays_no_tax() -> None:
    assert pay_tax("1000", "1257L") == D("0.00")
    assert annual_tax(D("1000"), parse_tax_code("1257L"), bands()[Region.RUK]) == D("0")


def test_a_weekly_period_is_annualised_by_fifty_two() -> None:
    assert pay_tax("600", "S1257L", periods=52) == D("71.21")


def test_periods_per_year_must_be_a_positive_whole_number() -> None:
    parsed = parse_tax_code("1257L")
    for bad in (0, -1, 1.5, True):
        with pytest.raises(DevolvedTaxError, match="periods_per_year"):
            period_tax(D("100"), bad, parsed, bands()[Region.RUK])  # type: ignore[arg-type]


def workers() -> list[WorkerPay]:
    return [
        WorkerPay("E1", "1257L", D("2500.00")),
        WorkerPay("E2", "S1257L", D("2500.00")),
        WorkerPay("E3", "C1257L", D("2500.00")),
    ]


def test_one_run_taxes_each_worker_on_the_bands_their_code_names() -> None:
    run = run_income_tax(workers(), PAY_DATE, 12, bands())
    assert [(line.employee_id, line.region, line.tax) for line in run.lines] == [
        ("E1", Region.RUK, D("290.50")),
        ("E2", Region.SCOTLAND, D("287.59")),
        ("E3", Region.WALES, D("290.50")),
    ]
    assert run.total() == D("868.59")
    assert run.total(Region.SCOTLAND) == D("287.59")
    assert run.count(Region.WALES) == 1


def test_the_region_is_not_taken_from_anything_but_the_tax_code() -> None:
    # Two workers on the same pay and the same bands differ only by the code prefix.
    run = run_income_tax(
        [WorkerPay("E1", "1257L", D("3000")), WorkerPay("E2", "S1257L", D("3000"))],
        PAY_DATE, 12, bands(),
    )
    assert run.lines[0].region != run.lines[1].region
    assert run.lines[0].tax != run.lines[1].tax


def test_a_worker_has_no_national_insurance_in_the_devolved_result() -> None:
    fields = set(run_income_tax(workers(), PAY_DATE, 12, bands()).lines[0].__dataclass_fields__)
    assert not {name for name in fields if "ni" in name.split("_")}


def test_an_employee_listed_twice_stops_the_run() -> None:
    with pytest.raises(DevolvedTaxError, match="appears twice"):
        run_income_tax(
            [WorkerPay("E1", "1257L", D("1")), WorkerPay("E1", "1257L", D("1"))],
            PAY_DATE, 12, bands(),
        )


def test_a_bad_tax_code_names_the_employee() -> None:
    with pytest.raises(DevolvedTaxError, match="employee E9: not a valid tax code"):
        run_income_tax([WorkerPay("E9", "ZZZ", D("1"))], PAY_DATE, 12, bands())


def test_a_region_with_no_bands_given_stops_the_run() -> None:
    only_uk = {Region.RUK: bands()[Region.RUK]}
    with pytest.raises(BandNotFoundError, match="SCOTLAND"):
        run_income_tax([WorkerPay("E2", "S1257L", D("1"))], PAY_DATE, 12, only_uk)


def test_floats_and_blank_employee_ids_are_refused() -> None:
    with pytest.raises(Exception, match="float"):
        WorkerPay("E1", "1257L", 2500.5)  # type: ignore[arg-type]
    with pytest.raises(DevolvedTaxError, match="employee_id"):
        WorkerPay(" ", "1257L", D("1"))


def test_export_has_a_row_per_worker_then_a_total_per_region() -> None:
    rows = run_rows(run_income_tax(workers(), PAY_DATE, 12, bands()))
    assert [r["employee_id"] or r["region"] for r in rows] == [
        "E1", "E2", "E3", "RUK TOTAL", "SCOTLAND TOTAL", "WALES TOTAL"
    ]
    assert rows[4]["tax"] == "287.59" and rows[3]["pay"] == "2500.00"


def test_export_file_is_utf8_with_a_bom_and_every_field_quoted() -> None:
    data = export_csv(run_income_tax(workers(), PAY_DATE, 12, bands()))
    assert data.startswith(b"\xef\xbb\xbf")
    first = data.decode("utf-8-sig").splitlines()[0]
    assert first == ",".join(f'"{c}"' for c in EXPORT_COLUMNS)


def example_bytes() -> bytes:
    return export_csv(run_income_tax(workers(), PAY_DATE, 12, bands()))


def test_worked_example_is_what_the_module_produces() -> None:
    assert (HANDBOOK / "devolved-income-tax-example.csv").read_bytes() == example_bytes()


def test_every_band_row_has_a_source_and_the_tax_year_dates() -> None:
    for row in read_rows("devolved-income-tax-bands.csv"):
        assert row["source_url"].startswith("https://www.gov.uk/"), row
        assert row["source_note"].strip(), row
        assert (row["valid_from"], row["valid_to"]) == ("2026-04-06", "2027-04-05"), row
