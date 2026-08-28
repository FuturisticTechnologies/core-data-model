"""Before and after check for pay run totals on a reference data change (SNOV-461).

Checks the sample of closed runs, the comparison with the stored totals, the reference
row named for each difference, the defects that no reference row explains, and the
worked example.
"""
from __future__ import annotations

import csv
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from app.core.reference_change_log import Change, ReferenceRow, changes_for, load_rows
from app.core.reference_change_regression import (
    COLUMNS,
    MEASURES,
    NO_CHANGE,
    REFERENCE_CHANGE,
    RUN_BEFORE_CHANGE,
    ClosedRun,
    RegressionError,
    candidates,
    cause_for,
    check_regression,
    compare_run,
    measures_for,
    reference_changes,
    regression_csv,
    regression_rows,
    sample_runs,
    totals,
)
from app.core.statutory_reference import SEED_ROWS

D = Decimal
HANDBOOK = Path(__file__).resolve().parents[2] / "docs" / "handbook"


def stored(**over: str) -> dict[str, str]:
    base = {
        "gross": "25000.00", "tax": "1200.00", "employee_ni": "800.00",
        "employer_ni": "415.00", "statutory": "0.00",
    }
    return {**base, **over}


def run(run_id: str, day: date, **over: str) -> ClosedRun:
    return ClosedRun(run_id, day, stored(**over))


def test_a_closed_run_keeps_all_five_totals_as_money() -> None:
    closed = run(" R1 ", date(2026, 4, 30), tax="1200.005")
    assert closed.run_id == "R1"
    assert tuple(closed.stored) == MEASURES
    assert closed.stored["tax"] == D("1200.01")


def test_a_missing_total_or_a_float_is_refused_not_read_as_zero() -> None:
    incomplete = {k: v for k, v in stored().items() if k != "statutory"}
    with pytest.raises(RegressionError, match="no statutory total"):
        ClosedRun("R1", date(2026, 4, 30), incomplete)
    with pytest.raises(RegressionError, match="float"):
        ClosedRun("R1", date(2026, 4, 30), {**stored(), "gross": 25000.5})
    with pytest.raises(RegressionError, match="run_id"):
        ClosedRun(" ", date(2026, 4, 30), stored())
    assert totals(stored(), "x")["gross"] == D("25000.00")


def runs(count: int) -> list[ClosedRun]:
    return [run(f"R{i:02d}", date(2026, 1, 1 + i)) for i in range(count)]


def test_a_sample_larger_than_the_runs_gives_every_run_in_date_order() -> None:
    mixed = [run("B", date(2026, 5, 1)), run("A", date(2026, 4, 1))]
    assert [r.run_id for r in sample_runs(mixed, 10)] == ["A", "B"]


def test_a_sample_is_spread_across_the_period_and_keeps_the_first_and_last() -> None:
    picked = [r.run_id for r in sample_runs(runs(11), 3)]
    assert picked == ["R00", "R05", "R10"]


def test_the_same_runs_are_picked_every_time_whatever_order_they_come_in() -> None:
    forward = runs(20)
    assert sample_runs(forward, 5) == sample_runs(list(reversed(forward)), 5)
    assert len({r.run_id for r in sample_runs(forward, 5)}) == 5


def test_a_sample_of_one_is_the_first_run() -> None:
    assert [r.run_id for r in sample_runs(runs(4), 1)] == ["R00"]


def test_a_run_listed_twice_or_an_empty_sample_is_refused() -> None:
    with pytest.raises(RegressionError, match="more than once"):
        sample_runs([*runs(3), runs(3)[0]], 2)
    with pytest.raises(RegressionError, match="at least one"):
        sample_runs(runs(3), 0)


def rows(*items: dict[str, str]) -> list[ReferenceRow]:
    return load_rows("ni", items, "period")


def ni_change(code: str, value: str, start: str, end: str | None, year: str) -> dict[str, str]:
    return {
        "code": code, "period": "weekly", "value": value, "valid_from": start,
        "valid_to": end or "", "tax_year": year, "source_url": "https://www.gov.uk/example",
    }


def two_years() -> list[Change]:
    return changes_for(rows(
        ni_change("ST", "96", "2025-04-06", "2026-04-05", "2025/26"),
        ni_change("ST", "96", "2026-04-06", "2027-04-05", "2026/27"),
        ni_change("PT", "242", "2025-04-06", "2026-04-05", "2025/26"),
        ni_change("PT", "250", "2026-04-06", "2027-04-05", "2026/27"),
    ))


def test_a_rollover_with_the_same_value_cannot_move_a_total() -> None:
    kept = reference_changes(two_years())
    assert [(c.code, c.change_type) for c in kept] == [
        ("PT", "introduced"), ("ST", "introduced"), ("PT", "changed"),
    ]


def test_each_dataset_moves_its_own_totals() -> None:
    (change, *_) = two_years()
    assert measures_for(change) == ("employee_ni", "employer_ni")
    paye = changes_for(load_rows("paye", [{
        "code": "BASIC_RATE", "value": "20", "valid_from": "2026-04-06",
        "valid_to": "2027-04-05", "tax_year": "2026/27",
    }]))[0]
    assert measures_for(paye) == ("tax",)


def test_a_code_can_be_narrowed_to_the_totals_it_moves() -> None:
    st = next(c for c in two_years() if c.code == "ST")
    assert measures_for(st, {"ST": ("employer_ni",)}) == ("employer_ni",)


def test_an_unknown_dataset_is_refused() -> None:
    odd = changes_for(load_rows("bonus", [{
        "code": "X", "value": "1", "valid_from": "2026-04-06", "tax_year": "2026/27",
    }]))[0]
    with pytest.raises(RegressionError, match="bonus"):
        measures_for(odd)


def at(day: date, measure: str = "employer_ni", rerun: str = "420.00"):
    (diff,) = compare_run(
        ClosedRun("R1", day, stored()), stored(**{measure: rerun})
    )
    return diff


def test_only_the_totals_that_differ_are_reported() -> None:
    closed = run("R1", date(2026, 4, 30))
    assert compare_run(closed, stored()) == []
    diffs = compare_run(closed, stored(tax="1215.00", statutory="10.00"))
    assert [(d.measure, d.difference) for d in diffs] == [
        ("tax", D("15.00")), ("statutory", D("10.00")),
    ]


def test_a_penny_is_a_difference() -> None:
    assert at(date(2026, 4, 30), "gross", "25000.01").difference == D("0.01")


def test_a_rerun_with_a_total_missing_is_refused() -> None:
    with pytest.raises(RegressionError, match="re-run of R1: no tax total"):
        compare_run(run("R1", date(2026, 4, 30)), {"gross": "1", "employee_ni": "1"})


def test_a_change_in_force_on_the_pay_date_explains_the_difference() -> None:
    cause, found = cause_for(at(date(2026, 4, 30)), two_years())
    assert cause == REFERENCE_CHANGE
    assert [c.code for c in found] == ["PT"]


def test_a_change_that_starts_on_the_pay_date_is_in_force_that_day() -> None:
    assert [c.tax_year for c in candidates(at(date(2026, 4, 6)), two_years())] == ["2026/27"]
    last_day = candidates(at(date(2026, 4, 5)), two_years())
    assert {c.tax_year for c in last_day} == {"2025/26"}


def test_a_difference_on_a_run_before_the_change_is_a_defect() -> None:
    cause, found = cause_for(at(date(2025, 3, 31)), two_years()[2:])
    assert (cause, found) == (RUN_BEFORE_CHANGE, [])


def test_a_difference_no_reference_row_could_cause_has_no_reference_row() -> None:
    cause, found = cause_for(at(date(2026, 4, 30), "gross", "26000.00"), two_years())
    assert (cause, found) == (NO_CHANGE, [])


def rerun_with(table: dict[str, dict[str, str]]):
    return lambda closed: {**closed.stored, **table.get(closed.run_id, {})}


def sample() -> list[ClosedRun]:
    return [
        run("R-03", date(2026, 3, 31)),
        run("R-04", date(2026, 4, 30)),
        run("R-05", date(2026, 5, 29)),
    ]


def test_runs_that_match_give_no_differences() -> None:
    result = check_regression(sample(), rerun_with({}), two_years(), 3)
    assert result.runs_checked == ("R-03", "R-04", "R-05")
    assert result.explained == () and result.runs_with_differences == []


def test_every_difference_is_explained_with_the_row_that_caused_it() -> None:
    table = {"R-04": {"employer_ni": "405.40"}, "R-05": {"gross": "25010.00"}}
    result = check_regression(sample(), rerun_with(table), two_years(), 3)
    assert result.runs_with_differences == ["R-04", "R-05"]
    assert [e.cause for e in result.explained] == [REFERENCE_CHANGE, NO_CHANGE]
    assert [e.difference.run_id for e in result.defects] == ["R-05"]
    assert result.count("employer_ni") == 1 and result.count("tax") == 0


def test_only_the_sampled_runs_are_rerun() -> None:
    seen: list[str] = []

    def rerun(closed: ClosedRun) -> dict[str, object]:
        seen.append(closed.run_id)
        return dict(closed.stored)

    check_regression(sample(), rerun, two_years(), 2)
    assert seen == ["R-03", "R-05"]


def test_the_changes_given_decide_what_is_expected() -> None:
    table = {"R-04": {"employer_ni": "405.40"}}
    narrowed = [c for c in two_years() if c.code == "PT"]
    with_st = check_regression(sample(), rerun_with(table), narrowed, 3, {"PT": ("employee_ni",)})
    assert [e.cause for e in with_st.explained] == [NO_CHANGE]


def test_rows_are_ordered_by_run_then_measure_and_name_the_reference_rows() -> None:
    table = {"R-04": {"employer_ni": "405.40", "employee_ni": "790.00"}}
    result = check_regression(sample(), rerun_with(table), two_years(), 3)
    out = regression_rows(result)
    assert [(r["run_id"], r["measure"]) for r in out] == [
        ("R-04", "employee_ni"), ("R-04", "employer_ni"),
    ]
    assert tuple(out[0]) == COLUMNS
    assert out[1]["difference"] == "-9.60" and out[1]["cause"] == "reference_change"
    assert out[1]["reference_rows"] == "ni PT weekly from 2026-04-06"


def test_the_file_is_utf8_with_a_bom_and_every_field_quoted() -> None:
    data = regression_csv(check_regression(sample(), rerun_with({}), two_years(), 3))
    assert data.startswith(b"\xef\xbb\xbf")
    assert data.decode("utf-8-sig").splitlines() == [",".join(f'"{c}"' for c in COLUMNS)]


def read_csv(name: str) -> list[dict[str, str]]:
    with (HANDBOOK / name).open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def real_changes() -> list[Change]:
    """The real 2026/27 rows for the changes the example puts under test."""
    every = changes_for([
        *load_rows("paye", read_csv("paye-reference-data.csv")),
        *load_rows("ni", read_csv("ni-reference-data.csv"), "period"),
        *load_rows("statutory", SEED_ROWS),
    ])
    wanted = {("ni", "ST", "weekly"), ("statutory", "SSP_WEEKLY_RATE", ""),
              ("statutory", "SMP_FLAT_RATE", "")}
    return [
        c for c in every
        if (c.dataset, c.code, c.qualifier) in wanted and c.tax_year == "2026/27"
    ]


def example_bytes() -> bytes:
    table = {
        "R-2026-03": {"employer_ni": "412.50"},
        "R-2026-04": {"employer_ni": "405.40", "statutory": "123.25"},
        "R-2026-05": {"gross": "25010.00", "statutory": "194.32"},
    }
    closed = [
        run("R-2026-03", date(2026, 3, 31), employer_ni="410.00"),
        run("R-2026-04", date(2026, 4, 30), employer_ni="415.00", statutory="118.75"),
        run("R-2026-05", date(2026, 5, 29), statutory="187.18"),
    ]
    return regression_csv(check_regression(closed, rerun_with(table), real_changes(), 3))


def test_worked_example_is_what_the_check_produces() -> None:
    assert (HANDBOOK / "reference-change-regression-example.csv").read_bytes() == example_bytes()


def test_the_example_has_one_expected_difference_per_kind_and_two_defects() -> None:
    out = list(csv.DictReader(example_bytes().decode("utf-8-sig").splitlines()))
    assert [(r["run_id"], r["measure"], r["cause"]) for r in out] == [
        ("R-2026-03", "employer_ni", RUN_BEFORE_CHANGE),
        ("R-2026-04", "employer_ni", REFERENCE_CHANGE),
        ("R-2026-04", "statutory", REFERENCE_CHANGE),
        ("R-2026-05", "gross", NO_CHANGE),
        ("R-2026-05", "statutory", REFERENCE_CHANGE),
    ]
