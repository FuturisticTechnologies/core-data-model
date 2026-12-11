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
    Payslip,
    ReconciliationError,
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
