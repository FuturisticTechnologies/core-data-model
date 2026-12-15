"""Employer NI and pension cost variance by month (SNOV-509).

Checks the monthly totals, the movement against the previous month and the same month last
year, the threshold, the causes given for a flagged movement and the report by employer and
NI category.
"""
from __future__ import annotations

import csv
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from app.core.employer_cost_variance import (
    ALL,
    CAUSE_HEADCOUNT,
    CAUSE_LEAVERS,
    CAUSE_RATE_CHANGE,
    CAUSE_STARTERS,
    CAUSE_UNEXPLAINED,
    COLUMNS,
    FLAGGED,
    NOT_COMPARABLE,
    WITHIN,
    CostLine,
    CostVarianceError,
    Totals,
    build_report,
    causes_for,
    compare,
    is_flagged,
    month_end,
    month_start,
    previous_month,
    rate_changed,
    report_csv,
    report_rows,
    require_threshold,
    same_month_last_year,
    totals_for,
    variance_percent,
)

D = Decimal
HANDBOOK = Path(__file__).resolve().parents[2] / "docs" / "handbook"


def line(
    employer: str = "EMP-1", month: date = date(2026, 6, 1), category: str = "A",
    headcount: int = 100, starters: int = 0, leavers: int = 0,
    ni: str = "10000.00", pension: str = "4000.00",
) -> CostLine:
    return CostLine(employer, month, category, headcount, starters, leavers, D(ni), D(pension))


def test_a_line_is_for_the_month_it_falls_in_and_keeps_money_to_the_penny() -> None:
    item = line(month=date(2026, 6, 17), category="a", ni="10000.005")
    assert item.month == date(2026, 6, 1)
    assert item.ni_category == "A"
    assert item.employer_ni == D("10000.01")


def test_a_line_must_have_an_employer_a_category_whole_counts_and_money() -> None:
    with pytest.raises(CostVarianceError, match="employer_id"):
        line(employer=" ")
    with pytest.raises(CostVarianceError, match="not an NI category"):
        line(category="Q")
    with pytest.raises(CostVarianceError, match="headcount"):
        line(headcount=-1)
    with pytest.raises(CostVarianceError, match="starters"):
        CostLine("E", date(2026, 6, 1), "A", 1, True, 0, D("1"), D("1"))  # type: ignore[arg-type]
    with pytest.raises(CostVarianceError, match="float"):
        CostLine("E", date(2026, 6, 1), "A", 1, 0, 0, 10.5, D("1"))  # type: ignore[arg-type]
    with pytest.raises(CostVarianceError, match="must not be negative"):
        line(pension="-1.00")


def test_month_helpers_cross_year_ends_and_leap_years() -> None:
    assert previous_month(date(2026, 1, 15)) == date(2025, 12, 1)
    assert same_month_last_year(date(2026, 3, 20)) == date(2025, 3, 1)
    assert month_end(date(2024, 2, 10)) == date(2024, 2, 29)
    assert month_start(date(2026, 6, 30)) == date(2026, 6, 1)


def test_totals_add_the_categories_for_all_and_are_none_when_there_is_no_line() -> None:
    lines = [
        line(category="A", headcount=100, starters=4, ni="1000.00", pension="400.00"),
        line(category="M", headcount=20, leavers=2, ni="150.50", pension="70.25"),
        line(employer="EMP-2", headcount=7, ni="999.00"),
    ]
    both = totals_for(lines, "EMP-1", ALL, date(2026, 6, 20))
    assert both == Totals(120, 4, 2, D("1150.50"), D("470.25"))
    assert totals_for(lines, "EMP-1", "M", date(2026, 6, 1)).headcount == 20
    assert totals_for(lines, "EMP-1", "A", date(2026, 5, 1)) is None
    assert totals_for(lines, "EMP-3", ALL, date(2026, 6, 1)) is None


def test_the_movement_is_a_percentage_of_the_baseline_and_none_for_a_nil_baseline() -> None:
    assert variance_percent(D("1000.00"), D("10000.00")) == D("10.00")
    assert variance_percent(D("-250.00"), D("1000.00")) == D("-25.00")
    assert variance_percent(D("1.00"), D("3.00")) == D("33.33")
    assert variance_percent(D("5.00"), D("0.00")) is None


def test_a_threshold_is_a_percentage_above_zero_and_never_a_float() -> None:
    assert require_threshold("10") == D("10")
    assert require_threshold(5) == D("5")
    with pytest.raises(CostVarianceError, match="float"):
        require_threshold(7.5)
    with pytest.raises(CostVarianceError, match="above zero"):
        require_threshold("0")
    with pytest.raises(CostVarianceError, match="not a number"):
        require_threshold("ten")


def test_a_movement_up_or_down_past_the_threshold_is_flagged() -> None:
    assert is_flagged(D("15.00"), D("10"))
    assert is_flagged(D("-15.00"), D("10"))
    assert not is_flagged(D("5.00"), D("10"))
    assert not is_flagged(None, D("10"))


def test_a_rate_change_counts_from_the_day_after_the_baseline_month_to_the_month_end() -> None:
    june, may = date(2026, 6, 1), date(2026, 5, 1)
    assert rate_changed([date(2026, 6, 1)], may, june)
    assert rate_changed([date(2026, 6, 30)], may, june)
    assert not rate_changed([date(2026, 5, 31)], may, june)
    assert not rate_changed([date(2026, 7, 1)], may, june)
    assert not rate_changed([], may, june)


def totals(headcount: int = 100, starters: int = 0, leavers: int = 0) -> Totals:
    return Totals(headcount, starters, leavers, D("1"), D("1"))


def test_more_people_and_starters_explain_a_cost_that_went_up() -> None:
    found = causes_for(
        totals(110, starters=10), totals(100), D("500"), rate_change=False, use_flows=True
    )
    assert found == (CAUSE_HEADCOUNT, CAUSE_STARTERS)


def test_fewer_people_and_leavers_explain_a_cost_that_went_down() -> None:
    found = causes_for(
        totals(95, leavers=5), totals(100), D("-500"), rate_change=False, use_flows=True
    )
    assert found == (CAUSE_HEADCOUNT, CAUSE_LEAVERS)


def test_headcount_has_to_move_the_same_way_as_the_cost() -> None:
    found = causes_for(totals(110), totals(100), D("-500"), rate_change=False, use_flows=True)
    assert found == (CAUSE_UNEXPLAINED,)


def test_a_rate_change_is_named_first_and_year_on_year_has_no_starters_or_leavers() -> None:
    found = causes_for(
        totals(110, starters=10), totals(100), D("500"), rate_change=True, use_flows=False
    )
    assert found == (CAUSE_RATE_CHANGE, CAUSE_HEADCOUNT)


def test_a_movement_nothing_explains_is_unexplained_not_guessed() -> None:
    found = causes_for(totals(), totals(), D("500"), rate_change=False, use_flows=True)
    assert found == (CAUSE_UNEXPLAINED,)


JUNE, MAY = date(2026, 6, 1), date(2026, 5, 1)


def move(current: Totals | None, baseline: Totals | None, threshold: str = "10", **kwargs):
    return compare(
        "EMP-1", "A", JUNE, "employer_ni", "previous_month", current, baseline, D(threshold),
        **kwargs,
    )


def costs(ni: str, headcount: int = 100, starters: int = 0, leavers: int = 0) -> Totals:
    return Totals(headcount, starters, leavers, D(ni), D("400.00"))


def test_a_movement_inside_the_threshold_is_within_it_with_no_causes() -> None:
    result = move(costs("10500.00"), costs("10000.00"))
    assert (result.status, result.percent, result.difference, result.causes) == (
        WITHIN, D("5.00"), D("500.00"), (),
    )
    assert result.baseline_month == MAY


def test_a_movement_past_the_threshold_is_flagged_with_its_causes() -> None:
    result = move(costs("12000.00", 110, starters=10), costs("10000.00", 100))
    assert (result.status, result.percent) == (FLAGGED, D("20.00"))
    assert result.causes == (CAUSE_HEADCOUNT, CAUSE_STARTERS)


def test_a_movement_exactly_at_the_threshold_is_flagged() -> None:
    result = move(costs("11000.00"), costs("10000.00"))
    assert (result.percent, result.status) == (D("10.00"), FLAGGED)


def test_a_rate_change_dates_are_used_for_the_cause() -> None:
    result = move(
        costs("12000.00"), costs("10000.00"), rate_change_dates=[date(2026, 6, 1)]
    )
    assert result.causes == (CAUSE_RATE_CHANGE,)


def test_no_baseline_or_a_nil_baseline_is_not_comparable_instead_of_a_percentage() -> None:
    none = move(costs("10000.00"), None)
    assert (none.status, none.baseline, none.percent, none.causes) == (
        NOT_COMPARABLE, None, None, (),
    )
    nil = move(costs("10000.00"), costs("0.00"))
    assert (nil.status, nil.baseline, nil.percent) == (NOT_COMPARABLE, D("0.00"), None)


def test_a_month_with_no_line_counts_as_nil_so_a_category_that_stopped_is_shown() -> None:
    result = move(None, costs("2000.00", 20))
    assert (result.current, result.difference, result.percent) == (
        D("0.00"), D("-2000.00"), D("-100.00"),
    )
    assert result.status == FLAGGED and result.causes == (CAUSE_HEADCOUNT,)


def test_the_same_month_last_year_comparison_uses_that_baseline_month() -> None:
    result = compare(
        "EMP-1", "A", JUNE, "employer_ni", "same_month_last_year", costs("12000.00"),
        costs("10000.00"), D("10"),
    )
    assert result.baseline_month == date(2025, 6, 1)


def sample_lines() -> list[CostLine]:
    june25, may26, june26 = date(2025, 6, 1), date(2026, 5, 1), date(2026, 6, 1)
    return [
        line("EMP-1", june26, "A", 100, 10, 0, "11000.00", "4000.00"),
        line("EMP-1", may26, "A", 90, 0, 0, "10000.00", "4000.00"),
        line("EMP-1", june25, "A", 95, 0, 0, "10800.00", "3900.00"),
        line("EMP-1", june26, "M", 20, 0, 3, "1500.00", "700.00"),
        line("EMP-1", may26, "M", 25, 0, 0, "2000.00", "800.00"),
        line("EMP-2", june26, "A", 10, 0, 0, "1000.00", "400.00"),
        line("EMP-2", may26, "A", 10, 0, 0, "1000.00", "400.00"),
        line("EMP-2", june25, "A", 10, 0, 0, "1000.00", "500.00"),
    ]


RATE_CHANGES = {"employer_ni": [date(2026, 4, 6)]}


def sample_report(threshold: str = "10"):
    return build_report(sample_lines(), date(2026, 6, 30), threshold, RATE_CHANGES)


def find(report, employer: str, category: str, measure: str, comparison: str):
    (found,) = (
        m for m in report.movements
        if (m.employer_id, m.ni_category, m.measure, m.comparison)
        == (employer, category, measure, comparison)
    )
    return found


def test_each_employer_has_its_total_first_then_each_category_for_both_comparisons() -> None:
    report = sample_report()
    assert len(report.movements) == 20
    assert [(m.employer_id, m.ni_category) for m in report.movements[::4]] == [
        ("EMP-1", "ALL"), ("EMP-1", "A"), ("EMP-1", "M"), ("EMP-2", "ALL"), ("EMP-2", "A"),
    ]
    assert [m.comparison for m in report.movements[:4]] == [
        "previous_month", "previous_month", "same_month_last_year", "same_month_last_year",
    ]


def test_a_category_is_explained_by_its_own_starters_and_leavers() -> None:
    a = find(sample_report(), "EMP-1", "A", "employer_ni", "previous_month")
    assert (a.percent, a.difference, a.causes) == (
        D("10.00"), D("1000.00"), (CAUSE_HEADCOUNT, CAUSE_STARTERS),
    )
    m = find(sample_report(), "EMP-1", "M", "employer_ni", "previous_month")
    assert (m.percent, m.causes) == (D("-25.00"), (CAUSE_HEADCOUNT, CAUSE_LEAVERS))


def test_a_category_with_no_line_last_year_is_not_comparable() -> None:
    m = find(sample_report(), "EMP-1", "M", "employer_ni", "same_month_last_year")
    assert (m.status, m.baseline) == (NOT_COMPARABLE, None)


def test_the_employer_total_adds_the_categories_and_names_the_rate_change() -> None:
    total = find(sample_report(), "EMP-1", ALL, "employer_ni", "same_month_last_year")
    assert (total.current, total.baseline, total.percent) == (
        D("12500.00"), D("10800.00"), D("15.74"),
    )
    assert total.causes == (CAUSE_RATE_CHANGE, CAUSE_HEADCOUNT)
    pension = find(sample_report(), "EMP-1", ALL, "employer_pension", "same_month_last_year")
    assert (pension.percent, pension.causes) == (D("20.51"), (CAUSE_HEADCOUNT,))


def test_a_movement_no_cause_explains_is_left_unexplained() -> None:
    report = sample_report()
    assert {(m.employer_id, m.ni_category) for m in report.unexplained} == {
        ("EMP-2", "A"), ("EMP-2", ALL),
    }
    assert len(report.flagged) == 7


def test_a_higher_threshold_flags_less() -> None:
    assert sample_report("50").flagged == ()


def test_two_lines_for_one_category_in_a_month_are_refused() -> None:
    with pytest.raises(CostVarianceError, match="two lines"):
        build_report([line(), line()], date(2026, 6, 1))


def test_the_rows_say_the_month_the_baseline_and_the_causes() -> None:
    rows = report_rows(sample_report())
    first = next(r for r in rows if r["ni_category"] == "A" and r["status"] == FLAGGED)
    assert (first["month"], first["baseline_month"], first["causes"]) == (
        "2026-06", "2026-05", "headcount_change;starters",
    )
    assert tuple(first) == COLUMNS
    assert all(r["status"] == FLAGGED for r in report_rows(sample_report(), flagged_only=True))


def test_the_file_is_utf8_with_a_bom_and_every_field_quoted() -> None:
    data = report_csv(sample_report())
    assert data.startswith(b"\xef\xbb\xbf")
    assert data.decode("utf-8-sig").splitlines()[0] == ",".join(f'"{c}"' for c in COLUMNS)


def example_bytes() -> bytes:
    return report_csv(sample_report())


def test_worked_example_is_what_the_report_produces() -> None:
    assert (HANDBOOK / "employer-cost-variance-example.csv").read_bytes() == example_bytes()


def test_the_example_has_a_blank_baseline_for_the_category_with_no_line_last_year() -> None:
    rows = list(csv.DictReader(example_bytes().decode("utf-8-sig").splitlines()))
    blank = [r for r in rows if r["status"] == NOT_COMPARABLE]
    assert {(r["ni_category"], r["baseline"]) for r in blank} == {("M", "")}
