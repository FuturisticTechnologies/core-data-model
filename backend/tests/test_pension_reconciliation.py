"""Pension contribution reconciliation against provider schedules (SNOV-446).

Tests for ``app.core.pension_reconciliation``: the per-worker comparison, the rule
that every difference has a recorded cause, workers assessed as not eligible being
shown rather than omitted, the schedule and stored-total tie-outs, and the export.
"""
from __future__ import annotations

import csv
from decimal import Decimal
from pathlib import Path

import pytest
from app.core.pension_reconciliation import (
    CHECK_SCHEDULE,
    CHECK_STORED,
    CHECK_UNEXPLAINED,
    CalculatedContribution,
    Cause,
    Explanation,
    Outcome,
    PensionReconciliationError,
    PensionTieOutError,
    ScheduleLine,
    ScheduleTotals,
    ScheduleTotalsError,
    UnexplainedDifferenceError,
    check_schedule_totals,
)

RUN = "PR-2026-08"


def calc(
    worker: str,
    employee: str = "50.00",
    employer: str = "75.00",
    outcome: Outcome = Outcome.ELIGIBLE_JOBHOLDER,
    run: str = RUN,
) -> CalculatedContribution:
    return CalculatedContribution(run, worker, outcome, Decimal(employee), Decimal(employer))


def sched(
    worker: str, employee: str = "50.00", employer: str = "75.00", run: str = RUN
) -> ScheduleLine:
    return ScheduleLine(run, worker, Decimal(employee), Decimal(employer))


def expl(
    worker: str, cause: Cause, employee: str, employer: str, run: str = RUN
) -> Explanation:
    return Explanation(run, worker, cause, Decimal(employee), Decimal(employer))


def test_amounts_are_two_place_decimals() -> None:
    line = CalculatedContribution(
        RUN, "W1", Outcome.ELIGIBLE_JOBHOLDER, Decimal("50"), "75.5"  # type: ignore[arg-type]
    )
    assert line.employer_amount == Decimal("75.50")


def test_floats_are_refused() -> None:
    with pytest.raises(PensionReconciliationError, match="float"):
        ScheduleLine(RUN, "W1", 50.0, Decimal("1.00"))  # type: ignore[arg-type]


def test_a_missing_amount_is_an_error_not_zero() -> None:
    with pytest.raises(PensionReconciliationError, match="employee_amount is missing"):
        ScheduleLine(RUN, "W1", None, Decimal("1.00"))  # type: ignore[arg-type]


def test_contributions_must_not_be_negative() -> None:
    with pytest.raises(PensionReconciliationError, match="must not be negative"):
        calc("W1", employee="-1.00")


def test_unknown_assessment_outcome_is_refused() -> None:
    with pytest.raises(PensionReconciliationError, match="unknown assessment outcome"):
        CalculatedContribution(RUN, "W1", "postponed", Decimal("0"), Decimal("0"))  # type: ignore[arg-type]


def test_explanations_are_signed_and_must_account_for_something() -> None:
    assert expl("W1", Cause.LEAVER, "-10.00", "0").employee_amount == Decimal("-10.00")
    with pytest.raises(PensionReconciliationError, match="must account for an amount"):
        expl("W1", Cause.LEAVER, "0", "0")


def test_unknown_cause_is_refused() -> None:
    with pytest.raises(PensionReconciliationError, match="unknown cause"):
        Explanation(RUN, "W1", "rounding", Decimal("1"), Decimal("0"))  # type: ignore[arg-type]


def test_schedule_that_adds_up_passes() -> None:
    lines = [sched("W1", "50.00", "75.00"), sched("W2", "25.50", "38.25")]
    check_schedule_totals(lines, ScheduleTotals(Decimal("75.50"), Decimal("113.25")))


def test_schedule_that_does_not_add_up_is_refused() -> None:
    lines = [sched("W1", "50.00", "75.00"), sched("W2", "25.50", "38.25")]
    with pytest.raises(ScheduleTotalsError, match=CHECK_SCHEDULE) as error:
        check_schedule_totals(lines, ScheduleTotals(Decimal("75.00"), Decimal("113.25")))
    assert "employee" in str(error.value)
    assert "employer" not in str(error.value)


def test_both_schedule_totals_are_reported() -> None:
    with pytest.raises(ScheduleTotalsError) as error:
        check_schedule_totals([sched("W1")], ScheduleTotals(Decimal("1.00"), Decimal("1.00")))
    assert "employee" in str(error.value) and "employer" in str(error.value)
