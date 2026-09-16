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
    reconcile_worker,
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


def test_a_worker_who_agrees_with_the_schedule_is_matched() -> None:
    result = reconcile_worker("W1", calc("W1"), sched("W1"), [])
    assert result.status == "matched"
    assert result.difference_employee == Decimal("0.00")
    assert result.causes == ()


def test_difference_is_platform_minus_provider() -> None:
    result = reconcile_worker("W1", calc("W1", "50.00", "75.00"), sched("W1", "47.00", "70.50"), [])
    assert result.difference_employee == Decimal("3.00")
    assert result.difference_employer == Decimal("4.50")


def test_a_worker_missing_from_the_schedule_counts_as_zero_there() -> None:
    result = reconcile_worker(
        "W1", calc("W1"), None, [expl("W1", Cause.LATE_JOINER, "50.00", "75.00")]
    )
    assert result.schedule_employee == Decimal("0.00")
    assert result.status == "explained"
    assert result.unexplained_employee == Decimal("0.00")


def test_a_worker_only_in_the_schedule_has_no_outcome() -> None:
    result = reconcile_worker(
        "W9",
        None,
        sched("W9", "10.00", "15.00"),
        [expl("W9", Cause.PROVIDER_ADJUSTMENT, "-10.00", "-15.00")],
    )
    assert result.outcome is None
    assert result.calculated_employee == Decimal("0.00")
    assert result.difference_employee == Decimal("-10.00")
    assert result.unexplained_employee == Decimal("0.00")


def test_explanations_for_the_same_cause_are_summed() -> None:
    result = reconcile_worker(
        "W1",
        calc("W1", "50.00", "75.00"),
        sched("W1", "20.00", "30.00"),
        [
            expl("W1", Cause.BACKDATED_CORRECTION, "10.00", "15.00"),
            expl("W1", Cause.BACKDATED_CORRECTION, "20.00", "30.00"),
        ],
    )
    assert len(result.causes) == 1
    assert result.causes[0].employee_amount == Decimal("30.00")
    assert result.unexplained_employee == Decimal("0.00")


def test_a_partly_explained_difference_leaves_a_remainder() -> None:
    result = reconcile_worker(
        "W1",
        calc("W1", "50.00", "75.00"),
        sched("W1", "0", "0"),
        [expl("W1", Cause.LATE_JOINER, "30.00", "75.00")],
    )
    assert result.unexplained_employee == Decimal("20.00")
    assert result.unexplained_employer == Decimal("0.00")


def test_an_explanation_that_overshoots_leaves_a_negative_remainder() -> None:
    result = reconcile_worker(
        "W1", calc("W1"), sched("W1"), [expl("W1", Cause.LEAVER, "5.00", "0.00")]
    )
    assert result.unexplained_employee == Decimal("-5.00")


def test_two_causes_are_listed_in_a_fixed_order() -> None:
    result = reconcile_worker(
        "W1",
        calc("W1", "50.00", "75.00"),
        sched("W1", "0", "0"),
        [
            expl("W1", Cause.OPT_OUT_REFUND, "20.00", "30.00"),
            expl("W1", Cause.LATE_JOINER, "30.00", "45.00"),
        ],
    )
    assert [c.cause for c in result.causes] == [Cause.LATE_JOINER, Cause.OPT_OUT_REFUND]
