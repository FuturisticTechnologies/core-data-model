"""Month-on-month payroll variance report (SNOV-445).

Tests for ``app.core.payroll_variance``: the baseline of previous comparable runs,
the variance amount and percentage, the configurable flag threshold, likely causes,
employees who are not comparable, the tie-out to stored pay run totals, and the
finance export.
"""
from __future__ import annotations

import csv
import io
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from app.core.payroll_variance import (
    BASELINE_RUNS,
    CHECK_CODE,
    DEFAULT_THRESHOLD_PERCENT,
    Cause,
    Measure,
    PayRun,
    RunLine,
    Status,
    VarianceError,
    VarianceTieOutError,
    comparable_history,
    employee_baseline,
)

MONTH_ENDS = {
    "R-04": date(2026, 4, 30),
    "R-05": date(2026, 5, 31),
    "R-06": date(2026, 6, 30),
    "R-07": date(2026, 7, 31),
    "R-08": date(2026, 8, 31),
}


def line(
    run_id: str,
    employee: str,
    gross: str,
    deductions: str,
    *,
    tax_code: str = "1257L",
    statutory: str = "0",
    new_starter: bool = False,
) -> RunLine:
    gross_d, deductions_d = Decimal(gross), Decimal(deductions)
    return RunLine(
        run_id=run_id,
        employee_number=employee,
        gross_pay=gross_d,
        total_deductions=deductions_d,
        net_pay=gross_d - deductions_d,
        tax_code=tax_code,
        statutory_pay=Decimal(statutory),
        new_starter=new_starter,
    )


def make_run(
    run_id: str,
    lines: list[RunLine],
    *,
    frequency: str = "monthly",
    period_end: date | None = None,
) -> PayRun:
    return PayRun(
        run_id=run_id,
        pay_frequency=frequency,
        period_end=period_end or MONTH_ENDS[run_id],
        lines=tuple(lines),
    )


def stored(run: PayRun) -> dict[str, Decimal]:
    return {
        "gross_earnings": run.total(Measure.GROSS),
        "total_deductions": run.total(Measure.DEDUCTIONS),
        "net_pay": run.total(Measure.NET),
    }


def steady_history(employees: tuple[str, ...] = ("E1",)) -> list[PayRun]:
    """Three monthly runs with every employee paid 2000.00 gross, 400.00 deductions."""
    return [
        make_run(rid, [line(rid, e, "2000.00", "400.00") for e in employees])
        for rid in ("R-05", "R-06", "R-07")
    ]


def test_net_pay_must_equal_gross_less_deductions() -> None:
    with pytest.raises(VarianceError, match="is not net"):
        RunLine("R-08", "E1", Decimal("2000.00"), Decimal("400.00"), Decimal("1700.00"), "1257L")


def test_floats_are_refused() -> None:
    with pytest.raises(VarianceError, match="float"):
        RunLine("R-08", "E1", 2000.0, Decimal("400.00"), Decimal("1600.00"), "1257L")  # type: ignore[arg-type]


def test_a_missing_figure_is_an_error_not_zero() -> None:
    with pytest.raises(VarianceError, match="gross_pay is missing"):
        RunLine("R-08", "E1", None, Decimal("0"), Decimal("0"), "1257L")  # type: ignore[arg-type]


def test_tax_code_is_normalised() -> None:
    assert line("R-08", "E1", "100.00", "10.00", tax_code=" 1257l ").tax_code == "1257L"


def test_pay_run_refuses_a_line_from_another_run() -> None:
    with pytest.raises(VarianceError, match="belongs to run R-07"):
        make_run("R-08", [line("R-07", "E1", "100.00", "10.00")])


def test_pay_run_refuses_an_employee_twice() -> None:
    with pytest.raises(VarianceError, match="appears twice"):
        make_run("R-08", [line("R-08", "E1", "100.00", "10.00"), line("R-08", "E1", "5.00", "0")])


def test_pay_run_totals_are_line_sums() -> None:
    run = make_run(
        "R-08",
        [line("R-08", "E1", "2000.00", "400.00"), line("R-08", "E2", "1800.50", "300.25")],
    )
    assert run.total(Measure.GROSS) == Decimal("3800.50")
    assert run.total(Measure.DEDUCTIONS) == Decimal("700.25")
    assert run.total(Measure.NET) == Decimal("3100.25")


def test_comparable_history_is_newest_first_and_drops_the_current_run() -> None:
    current = make_run("R-08", [line("R-08", "E1", "2000.00", "400.00")])
    history = [*steady_history(), current]
    assert [r.run_id for r in comparable_history(current, history)] == ["R-07", "R-06", "R-05"]


def test_comparable_history_ignores_other_pay_frequencies() -> None:
    current = make_run("R-08", [line("R-08", "E1", "2000.00", "400.00")])
    weekly = make_run(
        "W-1",
        [line("W-1", "E1", "500.00", "100.00")],
        frequency="weekly",
        period_end=date(2026, 7, 31),
    )
    assert comparable_history(current, [weekly, *steady_history()])[0].run_id == "R-07"
    assert "W-1" not in [r.run_id for r in comparable_history(current, [weekly])]


def test_comparable_history_ignores_runs_that_end_after_the_current_run() -> None:
    current = make_run("R-07", [line("R-07", "E1", "2000.00", "400.00")])
    later = make_run("R-08", [line("R-08", "E1", "2000.00", "400.00")])
    assert comparable_history(current, [later]) == []


def test_comparable_history_refuses_a_run_given_twice() -> None:
    current = make_run("R-08", [line("R-08", "E1", "2000.00", "400.00")])
    history = steady_history()
    with pytest.raises(VarianceError, match="appears twice"):
        comparable_history(current, [*history, history[0]])


def test_baseline_is_the_latest_three_runs_the_employee_was_paid_in() -> None:
    history = [
        make_run(rid, [line(rid, "E1", gross, "0")])
        for rid, gross in (("R-04", "1000.00"), ("R-05", "2000.00"), ("R-06", "3000.00"))
    ]
    history.append(make_run("R-07", [line("R-07", "E1", "4000.00", "0")]))
    current = make_run("R-08", [line("R-08", "E1", "5000.00", "0")])
    ordered = comparable_history(current, history)
    baseline = employee_baseline("E1", ordered)
    assert [b.run_id for b in baseline] == ["R-07", "R-06", "R-05"]
    assert len(baseline) == BASELINE_RUNS


def test_baseline_skips_runs_the_employee_was_not_in() -> None:
    history = [
        make_run("R-05", [line("R-05", "E1", "2000.00", "0")]),
        make_run("R-06", [line("R-06", "E2", "2000.00", "0")]),
        make_run("R-07", [line("R-07", "E1", "2000.00", "0")]),
    ]
    current = make_run("R-08", [line("R-08", "E1", "2000.00", "0")])
    baseline = employee_baseline("E1", comparable_history(current, history))
    assert [b.run_id for b in baseline] == ["R-07", "R-05"]
