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
    FREQUENCIES,
    NET_ABOVE_GROSS,
    ROUNDING,
    UNEXPLAINED,
    Payslip,
    ReconciliationError,
    cause_for,
    deducted_twice,
    expected_net,
    not_deducted,
    reconcile_payslip,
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
