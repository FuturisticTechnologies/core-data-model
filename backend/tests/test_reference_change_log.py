"""Reference data change log per tax year (SNOV-457).

Checks that rows are read from the CSV, the statutory seed list and the database shape,
that each rate's changes are listed with old and new value and source, that overlaps,
gaps and vanished rates are found, and what the checks say about the real reference data.
"""
from __future__ import annotations

import csv
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from app.core.reference_change_log import (
    CHANGE_COLUMNS,
    CHANGED,
    CHECK_COVERAGE,
    CHECK_GAP,
    CHECK_OVERLAP,
    CHECK_SOURCE,
    FINDING_COLUMNS,
    INTRODUCED,
    UNCHANGED,
    ChangeLogError,
    ReferenceRow,
    build_change_log,
    change_csv,
    change_rows,
    changes_for,
    check_coverage,
    check_periods,
    finding_csv,
    load_rows,
)
from app.core.statutory_reference import SEED_ROWS

D = Decimal
HANDBOOK = Path(__file__).resolve().parents[2] / "docs" / "handbook"
SRC = "https://www.gov.uk/example"


def row(
    code: str,
    value: str,
    start: str,
    end: str | None,
    year: str = "",
    source: str = SRC,
    **extra: str,
) -> dict[str, str]:
    return {"code": code, "value": value, "valid_from": start, "valid_to": end or "",
            "tax_year": year, "source_url": source, **extra}


def rows(*items: dict[str, str]) -> list[ReferenceRow]:
    return load_rows("test", items)


def test_rows_are_read_from_valid_dates_or_effective_dates() -> None:
    (a,) = rows(row("X", "1.50", "2026-04-06", "2027-04-05"))
    (b,) = load_rows("db", [{"code": "X", "value": D("1.5"), "effective_from": date(2026, 4, 6),
                             "effective_to": None, "tax_year": "2026/27", "source_url": SRC}])
    assert (a.effective_from, a.effective_to) == (date(2026, 4, 6), date(2027, 4, 5))
    assert a.value == D("1.50")
    assert (b.effective_to, b.value, b.tax_year) == (None, D("1.5"), "2026/27")


def test_a_row_without_a_tax_year_gets_the_one_its_start_date_is_in() -> None:
    assert rows(row("X", "1", "2026-04-05", None))[0].tax_year == "2025/26"
    assert rows(row("X", "1", "2026-04-06", None))[0].tax_year == "2026/27"


def test_a_qualifier_column_splits_one_code_into_separate_rates() -> None:
    loaded = load_rows("ni", [row("PT", "1", "2026-04-06", None, period="weekly"),
                              row("PT", "4", "2026-04-06", None, period="monthly")], "period")
    assert [r.qualifier for r in loaded] == ["weekly", "monthly"]
    assert loaded[0].key != loaded[1].key


def test_a_row_that_cannot_be_read_is_refused() -> None:
    cases = (
        (row("", "1", "2026-04-06", None), "no code"),
        (row("X", "1", "", None), "no start date"),
        (row("X", "1", "2026-04-06", "2026-04-05"), "before it starts"),
        (row("X", "abc", "2026-04-06", None), "not a number"),
        (row("X", "1", "06/04/2026", None), "ISO date"),
    )
    for bad, message in cases:
        with pytest.raises(ChangeLogError, match=message):
            rows(bad)
    with pytest.raises(ChangeLogError, match="float"):
        load_rows("t", [{"code": "X", "value": 1.5, "valid_from": "2026-04-06"}])


def rate_history() -> list[ReferenceRow]:
    return rows(
        row("RATE", "10", "2025-04-06", "2026-04-05", "2025/26"),
        row("RATE", "12", "2026-04-06", "2027-04-05", "2026/27"),
        row("RATE", "12", "2027-04-06", None, "2027/28"),
    )


def test_a_rate_is_introduced_then_changed_then_rolled_over() -> None:
    first, second, third = changes_for(rate_history())
    assert (first.change_type, first.old_value, first.new_value) == (INTRODUCED, None, D("10"))
    assert (second.change_type, second.old_value, second.new_value) == (CHANGED, D("10"), D("12"))
    assert (third.change_type, third.old_value, third.new_value) == (UNCHANGED, D("12"), D("12"))


def test_each_change_carries_its_dates_tax_year_and_source() -> None:
    second = changes_for(rate_history())[1]
    assert second.tax_year == "2026/27"
    assert (second.effective_from, second.effective_to) == (date(2026, 4, 6), date(2027, 4, 5))
    assert second.source == SRC


def test_rows_given_out_of_order_are_logged_in_date_order() -> None:
    shuffled = list(reversed(rate_history()))
    assert [c.change_type for c in changes_for(shuffled)] == [INTRODUCED, CHANGED, UNCHANGED]


def test_qualifiers_have_their_own_history() -> None:
    loaded = load_rows("ni", [
        row("PT", "242", "2025-04-06", "2026-04-05", period="weekly"),
        row("PT", "1048", "2025-04-06", "2026-04-05", period="monthly"),
        row("PT", "250", "2026-04-06", None, period="weekly"),
    ], "period")
    kinds = {(c.qualifier, c.change_type) for c in changes_for(loaded)}
    assert kinds == {("weekly", INTRODUCED), ("weekly", CHANGED), ("monthly", INTRODUCED)}


def test_the_log_is_ordered_by_tax_year_then_start_date() -> None:
    mixed = rows(
        row("B", "1", "2026-04-06", None, "2026/27"),
        row("A", "1", "2025-04-06", "2026-04-05", "2025/26"),
        row("A", "2", "2026-04-06", None, "2026/27"),
    )
    assert [(c.tax_year, c.code) for c in changes_for(mixed)] == [
        ("2025/26", "A"), ("2026/27", "A"), ("2026/27", "B")
    ]


def test_back_to_back_periods_are_correct() -> None:
    assert check_periods(rate_history()) == []


def test_a_period_that_starts_before_the_last_one_ends_is_an_overlap() -> None:
    found = check_periods(rows(
        row("X", "1", "2026-04-06", "2027-04-05"),
        row("X", "2", "2027-04-05", None),
    ))
    assert [f.check for f in found] == [CHECK_OVERLAP]
    assert "2026-04-06 to 2027-04-05 overlaps 2027-04-05 to open" in found[0].detail


def test_two_rows_with_the_same_start_overlap() -> None:
    found = check_periods(rows(row("X", "1", "2026-04-06", "2027-04-05"),
                               row("X", "2", "2026-04-06", "2027-04-05")))
    assert [f.check for f in found] == [CHECK_OVERLAP]


def test_an_open_ended_period_followed_by_another_overlaps() -> None:
    found = check_periods(
        rows(row("X", "1", "2026-04-06", None), row("X", "2", "2027-04-06", None))
    )
    assert [f.check for f in found] == [CHECK_OVERLAP]


def test_a_missing_day_is_a_gap_and_the_size_is_named() -> None:
    found = check_periods(rows(row("X", "1", "2026-04-06", "2027-04-04"),
                               row("X", "2", "2027-04-06", None)))
    assert [f.check for f in found] == [CHECK_GAP]
    assert "1 uncovered day(s)" in found[0].detail


def test_different_rates_are_not_compared_with_each_other() -> None:
    assert check_periods(rows(row("X", "1", "2026-04-06", "2027-04-05"),
                              row("Y", "1", "2026-04-06", "2027-04-05"))) == []


def test_a_row_with_no_source_is_found() -> None:
    found = check_periods(rows(row("X", "1", "2026-04-06", None, source="")))
    assert [f.check for f in found] == [CHECK_SOURCE]


def test_a_rate_that_vanishes_in_a_new_tax_year_is_found() -> None:
    found = check_coverage(rows(
        row("KEPT", "1", "2025-04-06", "2026-04-05", "2025/26"),
        row("KEPT", "1", "2026-04-06", None, "2026/27"),
        row("LOST", "1", "2025-04-06", "2026-04-05", "2025/26"),
    ))
    assert [(f.check, f.code) for f in found] == [(CHECK_COVERAGE, "LOST")]
    assert found[0].detail == "has rows for 2025/26 but none for 2026/27"


def test_a_dataset_that_has_not_moved_on_is_not_flagged() -> None:
    assert check_coverage(rows(row("LOST", "1", "2025-04-06", None, "2025/26"))) == []


def test_the_log_groups_changes_by_tax_year_without_rollovers() -> None:
    log = build_change_log(rate_history())
    grouped = log.by_tax_year()
    assert list(grouped) == ["2025/26", "2026/27"]
    assert list(log.by_tax_year(include_unchanged=True)) == ["2025/26", "2026/27", "2027/28"]
    assert log.is_clean


def test_the_log_carries_its_findings() -> None:
    log = build_change_log(rows(row("X", "1", "2026-04-06", "2027-04-04"),
                                row("X", "2", "2027-04-06", None)))
    assert not log.is_clean and [f.check for f in log.findings] == [CHECK_GAP]


def test_export_rows_have_old_and_new_value_and_the_source() -> None:
    (first, second) = change_rows(build_change_log(rate_history()))
    assert tuple(first) == CHANGE_COLUMNS
    assert (first["old_value"], first["new_value"]) == ("", "10")
    assert (second["old_value"], second["new_value"], second["source_url"]) == ("10", "12", SRC)
    assert first["effective_to"] == "2026-04-05"


def test_an_open_end_is_an_empty_cell() -> None:
    (only,) = change_rows(build_change_log(rows(row("X", "1", "2026-04-06", None))))
    assert only["effective_to"] == ""


def test_files_are_utf8_with_a_bom_and_every_field_quoted() -> None:
    log = build_change_log(rate_history())
    assert change_csv(log).startswith(b"\xef\xbb\xbf")
    assert change_csv(log).decode("utf-8-sig").splitlines()[0] == ",".join(
        f'"{c}"' for c in CHANGE_COLUMNS
    )
    assert finding_csv(log).decode("utf-8-sig").splitlines()[0] == ",".join(
        f'"{c}"' for c in FINDING_COLUMNS
    )


def read_csv(name: str) -> list[dict[str, str]]:
    with (HANDBOOK / name).open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def real_rows() -> list[ReferenceRow]:
    return [
        *load_rows("paye", read_csv("paye-reference-data.csv")),
        *load_rows("ni", read_csv("ni-reference-data.csv"), "period"),
        *load_rows("statutory", SEED_ROWS),
    ]


def real_log():
    return build_change_log(real_rows())


def test_paye_and_ni_reference_data_have_no_overlap_gap_or_missing_source() -> None:
    for dataset in ("paye", "ni"):
        mine = [r for r in real_rows() if r.dataset == dataset]
        assert build_change_log(mine).findings == (), dataset


def test_every_statutory_change_between_2025_26_and_2026_27_is_listed() -> None:
    changed = {
        c.code: (c.old_value, c.new_value)
        for c in real_log().changes if c.change_type == CHANGED
    }
    assert changed == {
        "SSP_WEEKLY_RATE": (D("118.75"), D("123.25")),
        "SSP_WAITING_DAYS": (D("3"), D("0")),
        "SMP_FLAT_RATE": (D("187.18"), D("194.32")),
        "SPP_FLAT_RATE": (D("187.18"), D("194.32")),
    }


def test_the_maternity_rate_starts_a_day_before_the_tax_year_with_no_gap() -> None:
    smp = [c for c in real_log().changes if c.code == "SMP_FLAT_RATE"]
    assert smp[0].effective_to == date(2026, 4, 4) and smp[1].effective_from == date(2026, 4, 5)
    assert smp[1].tax_year == "2026/27"
    assert not [f for f in real_log().findings if f.code == "SMP_FLAT_RATE"]


def test_the_known_finding_is_the_lower_earnings_limit_missing_for_2026_27() -> None:
    assert [(f.check, f.dataset, f.code, f.detail) for f in real_log().findings] == [
        (CHECK_COVERAGE, "statutory", "LEL_WEEKLY", "has rows for 2025/26 but none for 2026/27")
    ]


def test_the_checked_in_change_log_and_findings_are_what_the_code_produces() -> None:
    assert (HANDBOOK / "reference-data-change-log.csv").read_bytes() == example_bytes()
    assert (HANDBOOK / "reference-data-change-log-findings.csv").read_bytes() == findings_bytes()


def example_bytes() -> bytes:
    return change_csv(real_log())


def findings_bytes() -> bytes:
    return finding_csv(real_log())
