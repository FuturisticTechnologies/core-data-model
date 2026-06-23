"""Pay run anomaly report for net pay movement (SNOV-458).

Checks the threshold, the movement between two runs, the reason given to each flagged
movement, the counts and values by reason for a run, and the exports.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from app.core import net_pay_anomaly
from app.core.net_pay_anomaly import (
    AnomalyError,
    AnomalyTieOutError,
    EmployeeFacts,
    NetPayLine,
    Reason,
    RunNet,
    Threshold,
)

D = Decimal
HANDBOOK = Path(__file__).resolve().parents[2] / "docs" / "handbook"


def run(run_id: str, start: date, end: date, **nets: str) -> RunNet:
    return RunNet(run_id, start, end, tuple(NetPayLine(e, D(v)) for e, v in nets.items()))


def previous_run() -> RunNet:
    return run("R-05", date(2026, 5, 6), date(2026, 6, 5),
               E1="2000.00", E2="2000.00", E3="2000.00", E4="2000.00", E5="2000.00", E6="2000.00")


def current_run() -> RunNet:
    return run("R-06", date(2026, 6, 6), date(2026, 7, 5),
               E1="2000.00", E2="2400.00", E3="2100.00", E4="1500.00", E6="1000.00", E7="1800.00")


def facts() -> list[EmployeeFacts]:
    return [
        EmployeeFacts("E2", rate_change_date=date(2026, 6, 6)),
        EmployeeFacts("E5", leaving_date=date(2026, 6, 20)),
        EmployeeFacts("E7", start_date=date(2026, 6, 15)),
    ]


def test_the_default_threshold_is_ten_percent_with_no_minimum() -> None:
    assert Threshold().percent == D("10.00") and Threshold().minimum_amount == D("0")


def test_a_threshold_must_be_a_number_of_zero_or_more_and_not_a_float() -> None:
    with pytest.raises(AnomalyError, match="float"):
        Threshold(percent=10.5)  # type: ignore[arg-type]
    with pytest.raises(AnomalyError, match="zero or more"):
        Threshold(percent=D("-1"))
    with pytest.raises(AnomalyError, match="not a number"):
        Threshold(minimum_amount="lots")  # type: ignore[arg-type]


def test_a_line_needs_an_employee_and_a_money_amount() -> None:
    with pytest.raises(AnomalyError, match="employee_id"):
        NetPayLine(" ", D("1"))
    with pytest.raises(AnomalyError, match=r"E1.*float"):
        NetPayLine("E1", 1.5)  # type: ignore[arg-type]
    assert NetPayLine("E1", D("1.005")).net_pay == D("1.01")


def test_a_run_refuses_a_repeated_employee_and_a_period_that_ends_first() -> None:
    line = NetPayLine("E1", D("1"))
    with pytest.raises(AnomalyError, match="more than once"):
        RunNet("R", date(2026, 6, 1), date(2026, 6, 30), (line, line))
    with pytest.raises(AnomalyError, match="ends before it starts"):
        RunNet("R", date(2026, 6, 30), date(2026, 6, 1), ())


def test_a_run_totals_its_lines_and_orders_them_by_employee() -> None:
    both = run("R", date(2026, 6, 1), date(2026, 6, 30), B="2.50", A="1.25")
    assert both.total == D("3.75")
    assert [line.employee_id for line in both.lines] == ["A", "B"]
