"""Year-end tax and NI reconciliation against pay run totals (SNOV-459).

Checks that employee-level tax and NI are summed per tax year, reconciled to the pay run
totals, and that each difference is listed by pay run and by employee with its cause.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from app.core.year_end_reconciliation import (
    DIFFERENCE_COLUMNS,
    TOTAL_COLUMNS,
    Cause,
    EmployeeRunLine,
    EmployeeYearEnd,
    Measure,
    PayRunTotals,
    ReconciliationError,
    difference_csv,
    difference_rows,
    employee_differences,
    reconcile_year_end,
    run_differences,
    total_csv,
    total_rows,
    validate_inputs,
)

D = Decimal
HANDBOOK = Path(__file__).resolve().parents[2] / "docs" / "handbook"


def run(run_id: str, pay_date: date, tax: str, ni: str, er: str) -> PayRunTotals:
    return PayRunTotals(run_id, pay_date, D(tax), D(ni), D(er))


def line(run_id: str, employee: str, tax: str, ni: str, er: str) -> EmployeeRunLine:
    return EmployeeRunLine(run_id, employee, D(tax), D(ni), D(er))


def year_end(year: str, employee: str, tax: str, ni: str, er: str) -> EmployeeYearEnd:
    return EmployeeYearEnd(year, employee, D(tax), D(ni), D(er))


def runs() -> list[PayRunTotals]:
    return [
        run("R-2026-03", date(2026, 3, 31), "350.00", "140.00", "175.00"),
        run("R-2026-04", date(2026, 4, 30), "310.00", "124.00", "155.00"),
        run("R-2026-05", date(2026, 5, 29), "220.00", "132.00", "165.01"),
    ]


def lines() -> list[EmployeeRunLine]:
    return [
        line("R-2026-03", "E1", "200", "80", "100"),
        line("R-2026-03", "E2", "100", "40", "50"),
        line("R-2026-03", "E3", "50", "20", "25"),
        line("R-2026-04", "E1", "210", "84", "105"),
        line("R-2026-04", "E2", "100", "40", "50"),
        line("R-2026-05", "E1", "220", "88", "110"),
        line("R-2026-05", "E2", "110", "44", "55"),
    ]


def recorded() -> list[EmployeeYearEnd]:
    return [
        year_end("2025/26", "E1", "200", "80", "100"),
        year_end("2025/26", "E2", "100", "40", "50"),
        year_end("2025/26", "E3", "50", "20", "25"),
        year_end("2026/27", "E1", "430", "172", "215"),
        year_end("2026/27", "E2", "220", "84", "105"),
        year_end("2026/27", "E3", "50", "20", "25"),
    ]


def test_a_pay_run_knows_its_tax_year_from_its_pay_date() -> None:
    assert runs()[0].tax_year == "2025/26"
    assert runs()[1].tax_year == "2026/27"
    assert run("R", date(2026, 4, 5), "0", "0", "0").tax_year == "2025/26"
    assert run("R", date(2026, 4, 6), "0", "0", "0").tax_year == "2026/27"


def test_amounts_are_rounded_to_the_penny_and_floats_are_refused() -> None:
    assert line("R", "E", "1.005", "0", "0").tax == D("1.01")
    with pytest.raises(ReconciliationError, match="float"):
        EmployeeRunLine("R", "E", 1.5, D(0), D(0))  # type: ignore[arg-type]
    with pytest.raises(ReconciliationError, match="run R-1 tax"):
        PayRunTotals("R-1", date(2026, 4, 30), "abc", D(0), D(0))  # type: ignore[arg-type]


def test_identifiers_must_not_be_blank() -> None:
    with pytest.raises(ReconciliationError, match="run_id"):
        run(" ", date(2026, 4, 30), "0", "0", "0")
    with pytest.raises(ReconciliationError, match="employee_id"):
        line("R", " ", "0", "0", "0")


def test_duplicates_and_stray_lines_are_refused() -> None:
    with pytest.raises(ReconciliationError, match="listed more than once"):
        validate_inputs([*runs(), runs()[0]], lines())
    with pytest.raises(ReconciliationError, match="more than one line"):
        validate_inputs(runs(), [*lines(), lines()[0]])
    with pytest.raises(ReconciliationError, match="not given: R-9"):
        validate_inputs(runs(), [*lines(), line("R-9", "E1", "1", "1", "1")])


def found() -> dict[tuple[str, str], tuple[Decimal, Cause]]:
    diffs = run_differences(runs(), lines())
    return {(d.run_id, d.measure.value): (d.difference, d.cause) for d in diffs}


def test_only_the_runs_that_do_not_add_up_are_listed() -> None:
    assert set(found()) == {("R-2026-05", "tax"), ("R-2026-05", "employer_ni")}


def test_lines_that_exceed_the_total_by_exactly_one_line_name_that_cause() -> None:
    assert found()[("R-2026-05", "tax")] == (D("-110.00"), Cause.LINE_NOT_IN_RUN_TOTAL)


def test_a_penny_out_per_line_is_rounding() -> None:
    assert found()[("R-2026-05", "employer_ni")] == (D("0.01"), Cause.ROUNDING)


def test_two_pence_out_across_two_lines_is_still_rounding_but_three_is_not() -> None:
    two = run("R", date(2026, 5, 29), "100.02", "0", "0")
    three = run("R", date(2026, 5, 29), "100.03", "0", "0")
    pair = [line("R", "E1", "50", "0", "0"), line("R", "E2", "50", "0", "0")]
    assert run_differences([two], pair)[0].cause == Cause.ROUNDING
    assert run_differences([three], pair)[0].cause == Cause.RUN_TOTAL_UNMATCHED


def test_a_run_with_no_lines_is_named_even_for_a_penny() -> None:
    (diff,) = run_differences([run("R", date(2026, 5, 29), "0.01", "0", "0")], [])
    assert diff.cause == Cause.NO_LINES_FOR_RUN and diff.difference == D("0.01")


def test_a_total_above_the_lines_with_nothing_to_match_is_called_that() -> None:
    (diff,) = run_differences(
        [run("R", date(2026, 5, 29), "500", "0", "0")], [line("R", "E1", "100", "0", "0")]
    )
    assert diff.cause == Cause.RUN_TOTAL_UNMATCHED and diff.difference == D("400.00")


def test_lines_above_the_total_with_no_single_matching_line_are_unexplained() -> None:
    (diff,) = run_differences(
        [run("R", date(2026, 5, 29), "100", "0", "0")],
        [line("R", "E1", "70", "0", "0"), line("R", "E2", "70", "0", "0")],
    )
    assert diff.cause == Cause.UNEXPLAINED and diff.difference == D("-40.00")


def test_runs_are_checked_in_pay_date_order_and_carry_their_tax_year() -> None:
    diffs = run_differences(list(reversed(runs())), lines())
    assert [d.tax_year for d in diffs] == ["2026/27", "2026/27"]
    assert all(d.level == "run" and d.check == "YE-RUN-01" for d in diffs)


def employees() -> dict[tuple[str, str, str], tuple[Decimal, Cause]]:
    diffs = employee_differences(runs(), lines(), recorded())
    return {(d.tax_year, d.employee_id, d.measure.value): (d.difference, d.cause) for d in diffs}


def test_only_the_employees_that_do_not_agree_with_their_year_end_are_listed() -> None:
    assert {key[:2] for key in employees()} == {("2026/27", "E2"), ("2026/27", "E3")}


def test_an_employee_with_lines_and_a_gap_nothing_explains_is_unexplained() -> None:
    assert employees()[("2026/27", "E2", "tax")] == (D("10.00"), Cause.UNEXPLAINED)


def test_a_year_end_figure_that_is_a_line_in_another_tax_year_names_that_cause() -> None:
    for measure, amount in (("tax", "50.00"), ("employee_ni", "20.00"), ("employer_ni", "25.00")):
        assert employees()[("2026/27", "E3", measure)] == (D(amount), Cause.LINE_IN_OTHER_TAX_YEAR)


def test_an_employee_with_no_lines_and_no_other_year_line_is_named() -> None:
    (diff,) = employee_differences(
        runs()[:1],
        [line("R-2026-03", "E1", "0", "0", "0")],
        [year_end("2026/27", "E9", "40", "0", "0")],
    )
    assert diff.cause == Cause.NO_LINES_FOR_EMPLOYEE and diff.employee_id == "E9"


def test_an_employee_with_lines_but_no_year_end_record_is_compared_with_zero() -> None:
    diffs = employee_differences(runs(), lines(), recorded()[:-1])
    extra = [d for d in diffs if d.employee_id == "E3" and d.tax_year == "2026/27"]
    assert extra == []  # E3 has no lines that year either
    without_e1 = [y for y in recorded() if y.employee_id != "E1"]
    missing = employee_differences(runs(), lines(), without_e1)
    assert {(d.tax_year, d.employee_id) for d in missing if d.employee_id == "E1"} == {
        ("2025/26", "E1"), ("2026/27", "E1")
    }
    assert all(d.control == D("0.00") for d in missing if d.employee_id == "E1")


def test_the_year_end_cannot_list_an_employee_twice_for_a_year() -> None:
    with pytest.raises(ReconciliationError, match="twice"):
        employee_differences(runs(), lines(), [*recorded(), recorded()[0]])


def test_employee_differences_carry_their_check_code() -> None:
    assert {d.check for d in employee_differences(runs(), lines(), recorded())} == {"YE-EMP-01"}


def reports():
    return reconcile_year_end(runs(), lines(), recorded())


def test_there_is_a_report_for_each_tax_year_oldest_first() -> None:
    assert [r.tax_year for r in reports()] == ["2025/26", "2026/27"]


def test_a_tax_year_where_everything_agrees_is_reconciled() -> None:
    first, second = reports()
    assert first.is_reconciled and not second.is_reconciled
    assert len(first.differences) == 0 and len(second.differences) == 6


def test_totals_come_from_the_lines_the_runs_and_the_year_end() -> None:
    totals = {t.measure: t for t in reports()[1].totals}
    tax = totals[Measure.TAX]
    assert (tax.employee_lines, tax.pay_runs) == (D("640.00"), D("530.00"))
    assert tax.year_end == D("700.00")
    assert (tax.run_difference, tax.year_end_difference) == (D("-110.00"), D("60.00"))
    assert totals[Measure.EMPLOYER_NI].run_difference == D("0.01")
    assert totals[Measure.EMPLOYEE_NI].run_difference == D("0.00")


def test_run_level_differences_add_up_to_the_tax_year_difference() -> None:
    report = reports()[1]
    for total in report.totals:
        run_level = sum(
            (
                d.difference
                for d in report.differences
                if d.level == "run" and d.measure == total.measure
            ),
            D("0"),
        )
        assert run_level == total.run_difference


def test_without_year_end_figures_only_the_pay_runs_are_reconciled() -> None:
    report = reconcile_year_end(runs(), lines())[1]
    assert all(t.year_end is None and t.year_end_difference is None for t in report.totals)
    assert {d.level for d in report.differences} == {"run"}


def test_a_year_with_only_year_end_figures_still_gets_a_report() -> None:
    only = reconcile_year_end([], [], [year_end("2024/25", "E1", "10", "0", "0")])
    assert [r.tax_year for r in only] == ["2024/25"]
    assert [d.cause for d in only[0].differences] == [Cause.NO_LINES_FOR_EMPLOYEE]


def test_difference_rows_list_pay_runs_first_then_employees() -> None:
    rows = difference_rows(reports())
    levels = [r["level"] for r in rows]
    assert levels == ["run", "run", "employee", "employee", "employee", "employee"]
    assert tuple(rows[0]) == DIFFERENCE_COLUMNS
    first = (rows[0]["pay_run_id"], rows[0]["measure"], rows[0]["difference"])
    assert first == ("R-2026-05", "employer_ni", "0.01")
    assert rows[1]["cause"] == "an_employee_line_is_not_in_the_run_total"


def test_total_rows_have_a_row_per_tax_year_and_measure() -> None:
    rows = total_rows(reports())
    assert len(rows) == 6 and tuple(rows[0]) == TOTAL_COLUMNS
    plain = total_rows(reconcile_year_end(runs(), lines()))
    assert plain[0]["year_end"] == ""


def test_files_are_utf8_with_a_bom_and_every_field_quoted() -> None:
    files = (
        (difference_csv(reports()), DIFFERENCE_COLUMNS),
        (total_csv(reports()), TOTAL_COLUMNS),
    )
    for data, columns in files:
        assert data.startswith(b"\xef\xbb\xbf")
        assert data.decode("utf-8-sig").splitlines()[0] == ",".join(f'"{c}"' for c in columns)


def example_bytes() -> bytes:
    return difference_csv(reports())


def totals_bytes() -> bytes:
    return total_csv(reports())


def test_worked_examples_are_what_the_reconciliation_produces() -> None:
    differences = HANDBOOK / "year-end-reconciliation-differences-example.csv"
    assert differences.read_bytes() == example_bytes()
    assert (HANDBOOK / "year-end-reconciliation-totals-example.csv").read_bytes() == totals_bytes()
