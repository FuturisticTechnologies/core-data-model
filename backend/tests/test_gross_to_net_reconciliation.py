"""Gross-to-net reconciliation by pay frequency (SNOV-508).

Checks that gross less tax, NI, pension and other deductions is compared with net pay for
every payslip, the cause given for each payslip that does not add up, and the totals and
exceptions for each pay run and pay frequency.
"""
from __future__ import annotations

import csv
from decimal import Decimal
from pathlib import Path

import pytest
from app.core.gross_to_net_reconciliation import (
    EXCEPTION_COLUMNS,
    FREQUENCIES,
    FREQUENCY_COLUMNS,
    NET_ABOVE_GROSS,
    ROUNDING,
    RUN_COLUMNS,
    UNEXPLAINED,
    Payslip,
    ReconciliationError,
    cause_for,
    deducted_twice,
    exception_rows,
    exceptions_csv,
    expected_net,
    frequencies_csv,
    frequency_rows,
    not_deducted,
    reconcile,
    reconcile_payslip,
    run_rows,
    runs_csv,
)
from app.core.synthetic_payroll import SCALES, generate_dataset

D = Decimal
HANDBOOK = Path(__file__).resolve().parents[2] / "docs" / "handbook"


def slip(
    payslip_id: str = "S1", run: str = "R1", employee: str = "E1", frequency: str = "monthly",
    **over: str,
) -> Payslip:
    base = {
        "gross_pay": "2000.00", "tax": "300.00", "employee_ni": "120.00",
        "employee_pension": "80.00", "other_deductions": "0.00", "net_pay": "1500.00",
    }
    return Payslip(payslip_id, run, employee, frequency, **{**base, **over})  # type: ignore[arg-type]


def test_a_payslip_keeps_every_amount_as_money() -> None:
    item = slip(tax="300.005")
    assert item.tax == D("300.01")
    assert item.frequency == "monthly"


def test_a_frequency_can_be_written_with_a_hyphen_or_capitals() -> None:
    assert slip(frequency="Four-Weekly").frequency == "four_weekly"


def test_an_unknown_frequency_ids_floats_and_negative_amounts_are_refused() -> None:
    with pytest.raises(ReconciliationError, match="not a pay frequency"):
        slip(frequency="daily")
    with pytest.raises(ReconciliationError, match="payslip_id"):
        slip(payslip_id=" ")
    with pytest.raises(ReconciliationError, match="float"):
        Payslip("S", "R", "E", "weekly", 100.5, "0", "0", "0", "0", "0")  # type: ignore[arg-type]
    with pytest.raises(ReconciliationError, match="tax must not be negative"):
        slip(tax="-1.00")


def test_a_penny_either_way_is_rounding() -> None:
    assert cause_for(slip(), D("0.01")) == ROUNDING
    assert cause_for(slip(), D("-0.01")) == ROUNDING


def test_net_higher_by_exactly_one_deduction_means_it_was_not_taken_off() -> None:
    assert cause_for(slip(), D("300.00")) == not_deducted("tax")
    assert cause_for(slip(), D("80.00")) == not_deducted("employee_pension")
    assert not_deducted("tax") == "tax_not_deducted"


def test_net_lower_by_exactly_one_deduction_means_it_was_taken_twice() -> None:
    assert cause_for(slip(), D("-120.00")) == deducted_twice("employee_ni")
    assert deducted_twice("employee_ni") == "employee_ni_deducted_twice"


def test_two_deductions_of_the_same_size_give_the_first_in_the_order_they_are_taken() -> None:
    item = slip(tax="100.00", employee_ni="100.00")
    assert cause_for(item, D("100.00")) == not_deducted("tax")


def test_a_deduction_of_nothing_cannot_explain_a_difference() -> None:
    item = slip(tax="0.00", net_pay="1500.50")
    assert cause_for(item, D("0.50")) == UNEXPLAINED


def test_net_above_gross_is_named_when_nothing_more_specific_fits() -> None:
    assert cause_for(slip(net_pay="3000.00"), D("1500.00")) == NET_ABOVE_GROSS


def test_anything_else_is_unexplained() -> None:
    assert cause_for(slip(), D("7.77")) == UNEXPLAINED


def test_a_payslip_that_adds_up_has_no_difference_and_no_cause() -> None:
    result = reconcile_payslip(slip())
    assert (result.expected_net, result.difference, result.cause, result.ok) == (
        D("1500.00"), D("0.00"), None, True,
    )


def test_a_payslip_that_does_not_add_up_gets_the_difference_and_its_cause() -> None:
    result = reconcile_payslip(slip(net_pay="1800.00"))
    assert (result.difference, result.cause, result.ok) == (D("300.00"), "tax_not_deducted", False)


def test_the_difference_is_stored_net_less_the_net_the_components_give() -> None:
    assert reconcile_payslip(slip(net_pay="1490.00")).difference == D("-10.00")
    assert expected_net(slip()) == D("1500.00")


def test_other_deductions_are_taken_off_gross_like_any_other() -> None:
    item = slip(other_deductions="50.00", net_pay="1450.00")
    assert expected_net(item) == D("1450.00")
    assert reconcile_payslip(item).ok


def test_other_deductions_that_were_not_taken_off_are_named() -> None:
    result = reconcile_payslip(slip(other_deductions="50.00", net_pay="1500.00"))
    assert (result.difference, result.cause) == (D("50.00"), "other_deductions_not_deducted")


def test_a_penny_is_rounding_and_two_pence_is_not() -> None:
    assert reconcile_payslip(slip(net_pay="1500.01")).cause == ROUNDING
    assert reconcile_payslip(slip(net_pay="1500.02")).cause == UNEXPLAINED


def run_slips() -> list[Payslip]:
    return [
        slip("S1", "W1", "E1", "weekly", gross_pay="500.00", tax="60.00", employee_ni="30.00",
             employee_pension="20.00", net_pay="390.00"),
        slip("S2", "W1", "E2", "weekly", gross_pay="400.00", tax="40.00", employee_ni="20.00",
             employee_pension="16.00", net_pay="324.00"),
        slip("S3", "M1", "E1", "monthly", net_pay="1800.00"),
        slip("S4", "M1", "E2", "monthly", other_deductions="50.00", net_pay="1450.00"),
        slip("S5", "M1", "E3", "monthly", net_pay="1500.00"),
    ]


def test_payslips_are_reconciled_in_run_then_employee_order() -> None:
    result = reconcile(reversed(run_slips()))
    assert [(r.payslip.pay_run_id, r.payslip.employee_id) for r in result.reconciled] == [
        ("M1", "E1"), ("M1", "E2"), ("M1", "E3"), ("W1", "E1"), ("W1", "E2"),
    ]
    assert [r.payslip.payslip_id for r in result.exceptions] == ["S3"]


def test_each_run_has_its_totals_and_its_number_of_exceptions() -> None:
    weekly = next(r for r in reconcile(run_slips()).runs if r.pay_run_id == "W1")
    assert (weekly.payslips, weekly.gross_pay, weekly.net_pay) == (2, D("900.00"), D("714.00"))
    assert (weekly.expected_net, weekly.difference, weekly.exceptions) == (
        D("714.00"), D("0.00"), 0,
    )
    monthly = next(r for r in reconcile(run_slips()).runs if r.pay_run_id == "M1")
    assert (monthly.difference, monthly.exceptions) == (D("300.00"), 1)
    assert monthly.other_deductions == D("50.00") and monthly.tax == D("900.00")


def test_runs_are_ordered_by_frequency_then_id() -> None:
    assert [r.pay_run_id for r in reconcile(run_slips()).runs] == ["W1", "M1"]


def test_a_payslip_listed_twice_or_two_in_one_run_is_refused() -> None:
    with pytest.raises(ReconciliationError, match="listed more than once"):
        reconcile([slip(), slip()])
    with pytest.raises(ReconciliationError, match="more than one payslip"):
        reconcile([slip("S1"), slip("S2")])


def test_a_run_that_mixes_pay_frequencies_is_refused() -> None:
    with pytest.raises(ReconciliationError, match="run R1 mixes pay frequencies: monthly, weekly"):
        reconcile([slip("S1", employee="E1"), slip("S2", employee="E2", frequency="weekly")])


def test_all_four_frequencies_are_reported_even_with_no_runs() -> None:
    rows = frequency_rows(reconcile(run_slips()))
    assert [r["frequency"] for r in rows] == list(FREQUENCIES)
    fortnightly = next(r for r in rows if r["frequency"] == "fortnightly")
    assert (fortnightly["runs"], fortnightly["payslips"], fortnightly["gross_pay"]) == (
        "0", "0", "0.00",
    )
    monthly = next(r for r in rows if r["frequency"] == "monthly")
    assert (monthly["runs"], monthly["payslips"], monthly["exceptions"]) == ("1", "3", "1")


def test_the_run_totals_add_up_to_the_frequency_totals() -> None:
    result = reconcile(run_slips())
    assert sum(r.gross_pay for r in result.runs) == sum(
        D(row["gross_pay"]) for row in frequency_rows(result)
    )


def test_the_exceptions_have_the_cause_and_leave_out_the_payslips_that_add_up() -> None:
    rows = exception_rows(reconcile(run_slips()))
    assert [(r["payslip_id"], r["difference"], r["cause"]) for r in rows] == [
        ("S3", "300.00", "tax_not_deducted"),
    ]
    assert tuple(rows[0]) == EXCEPTION_COLUMNS


def test_a_run_with_no_exceptions_gives_the_header_only() -> None:
    data = exceptions_csv(reconcile([slip()]))
    assert data.decode("utf-8-sig").splitlines() == [
        ",".join(f'"{c}"' for c in EXCEPTION_COLUMNS)
    ]


def test_the_files_are_utf8_with_a_bom_and_every_field_quoted() -> None:
    result = reconcile(run_slips())
    for data, columns in ((runs_csv(result), RUN_COLUMNS),
                          (frequencies_csv(result), FREQUENCY_COLUMNS)):
        assert data.startswith(b"\xef\xbb\xbf")
        assert data.decode("utf-8-sig").splitlines()[0] == ",".join(f'"{c}"' for c in columns)
    assert tuple(run_rows(result)[0]) == RUN_COLUMNS


def example_slips() -> list[Payslip]:
    return [
        slip("W-1", "WK-2026-30", "E1", "weekly", gross_pay="500.00", tax="60.00",
             employee_ni="30.00", employee_pension="20.00", net_pay="390.00"),
        slip("W-2", "WK-2026-30", "E2", "weekly", gross_pay="400.00", tax="40.00",
             employee_ni="20.00", employee_pension="16.00", net_pay="324.00"),
        slip("F-1", "FN-2026-15", "E3", "fortnightly", gross_pay="1000.00", tax="120.00",
             employee_ni="60.00", employee_pension="40.00", net_pay="780.00"),
        slip("F-2", "FN-2026-15", "E4", "fortnightly", gross_pay="900.00", tax="100.00",
             employee_ni="50.00", employee_pension="36.00", net_pay="714.01"),
        slip("4-1", "4W-2026-08", "E5", "four_weekly", gross_pay="2000.00", tax="250.00",
             employee_ni="130.00", employee_pension="80.00", net_pay="1540.00"),
        slip("4-2", "4W-2026-08", "E6", "four_weekly", gross_pay="1800.00", tax="220.00",
             employee_ni="110.00", employee_pension="72.00", net_pay="1398.00"),
        slip("M-1", "MN-2026-07", "E07", "monthly", gross_pay="3000.00", tax="400.00",
             employee_ni="200.00", employee_pension="120.00", other_deductions="25.00",
             net_pay="2280.00"),
        slip("M-2", "MN-2026-07", "E08", "monthly", gross_pay="2500.00", tax="320.00",
             employee_ni="160.00", employee_pension="100.00", net_pay="1920.00"),
        slip("M-3", "MN-2026-07", "E09", "monthly", gross_pay="2200.00", tax="270.00",
             employee_ni="140.00", employee_pension="88.00", net_pay="3500.00"),
        slip("M-4", "MN-2026-07", "E10", "monthly", gross_pay="2000.00", tax="240.00",
             employee_ni="120.00", employee_pension="80.00", other_deductions="30.00",
             net_pay="1450.00"),
    ]


def example_bytes() -> bytes:
    return exceptions_csv(reconcile(example_slips()))


def example_runs_bytes() -> bytes:
    return runs_csv(reconcile(example_slips()))


def example_frequencies_bytes() -> bytes:
    return frequencies_csv(reconcile(example_slips()))


def test_worked_examples_are_what_the_reconciliation_produces() -> None:
    for name, produced in (
        ("gross-to-net-exceptions-example.csv", example_bytes()),
        ("gross-to-net-runs-example.csv", example_runs_bytes()),
        ("gross-to-net-frequencies-example.csv", example_frequencies_bytes()),
    ):
        assert (HANDBOOK / name).read_bytes() == produced, name


def test_the_example_has_one_exception_of_each_kind_of_cause() -> None:
    rows = list(csv.DictReader(example_bytes().decode("utf-8-sig").splitlines()))
    assert [(r["payslip_id"], r["cause"]) for r in rows] == [
        ("F-2", "rounding"),
        ("M-1", "other_deductions_not_deducted"),
        ("M-3", "net_pay_above_gross_pay"),
        ("M-4", "employee_pension_deducted_twice"),
    ]


def test_the_generated_payroll_reconciles_with_no_exceptions_at_every_frequency() -> None:
    data = generate_dataset(SCALES["smoke"], 508)
    frequency = {run.run_id: run.pay_frequency for run in data.pay_runs}
    slips = [
        Payslip(
            p.payslip_id, p.run_id, p.worker_id, frequency[p.run_id], p.gross_pay, p.tax,
            p.employee_ni, D("0"), p.other_deductions, p.net_pay,
        )
        for p in data.payslips
    ]
    result = reconcile(slips)
    assert result.exceptions == ()
    assert all(row["runs"] != "0" for row in frequency_rows(result))


def test_one_changed_net_pay_in_the_generated_payroll_is_the_only_exception() -> None:
    data = generate_dataset(SCALES["smoke"], 508)
    frequency = {run.run_id: run.pay_frequency for run in data.pay_runs}
    slips = [
        Payslip(
            p.payslip_id, p.run_id, p.worker_id, frequency[p.run_id], p.gross_pay, p.tax,
            p.employee_ni, D("0"), p.other_deductions,
            p.net_pay + D("5.00") if i == 3 else p.net_pay,
        )
        for i, p in enumerate(data.payslips)
    ]
    (only,) = reconcile(slips).exceptions
    assert only.difference == D("5.00")
