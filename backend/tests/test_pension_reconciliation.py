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
    EXPORT_COLUMNS,
    CalculatedContribution,
    Cause,
    Explanation,
    Outcome,
    PensionReconciliationError,
    PensionTieOutError,
    RunReconciliation,
    ScheduleLine,
    ScheduleTotals,
    ScheduleTotalsError,
    UnexplainedDifferenceError,
    build_reconciliation,
    check_schedule_totals,
    export_csv,
    export_rows,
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


def scenario() -> tuple[list[CalculatedContribution], list[ScheduleLine], list[Explanation]]:
    """Six workers: one matched, three explained differences, two not eligible."""
    calculated = [
        calc("W001", "50.00", "75.00"),
        calc("W002", "60.00", "90.00"),
        calc("W003", "40.00", "60.00"),
        calc("W004", "0.00", "0.00", Outcome.NON_ELIGIBLE_JOBHOLDER),
        calc("W005", "0.00", "0.00", Outcome.ENTITLED_WORKER),
        calc("W006", "45.00", "67.50"),
    ]
    schedule = [
        sched("W001", "50.00", "75.00"),
        sched("W004", "0.00", "0.00"),
        sched("W005", "0.00", "0.00"),
        sched("W006", "47.00", "70.50"),
    ]
    explanations = [
        expl("W002", Cause.LATE_JOINER, "60.00", "90.00"),
        expl("W003", Cause.OPT_OUT_REFUND, "40.00", "60.00"),
        expl("W006", Cause.BACKDATED_CORRECTION, "-2.00", "-3.00"),
    ]
    return calculated, schedule, explanations


def stored_for(calculated: list[CalculatedContribution]) -> dict[str, Decimal]:
    return {
        "employee_pension_total": sum((c.employee_amount for c in calculated), Decimal("0.00")),
        "employer_pension_total": sum((c.employer_amount for c in calculated), Decimal("0.00")),
    }


def control_for(schedule: list[ScheduleLine]) -> ScheduleTotals:
    return ScheduleTotals(
        sum((s.employee_amount for s in schedule), Decimal("0.00")),
        sum((s.employer_amount for s in schedule), Decimal("0.00")),
    )


def build(
    calculated: list[CalculatedContribution],
    schedule: list[ScheduleLine],
    explanations: list[Explanation],
) -> RunReconciliation:
    return build_reconciliation(
        RUN,
        calculated,
        schedule,
        explanations,
        stored_totals=stored_for(calculated),
        schedule_totals=control_for(schedule),
    )


def test_every_worker_appears_including_those_not_eligible() -> None:
    report = build(*scenario())
    assert [w.worker_id for w in report.workers] == [f"W00{i}" for i in range(1, 7)]
    assert report.outcome_counts == {
        Outcome.ELIGIBLE_JOBHOLDER: 4,
        Outcome.NON_ELIGIBLE_JOBHOLDER: 1,
        Outcome.ENTITLED_WORKER: 1,
    }
    ineligible = {w.worker_id: w for w in report.workers if w.worker_id in ("W004", "W005")}
    assert ineligible["W004"].outcome is Outcome.NON_ELIGIBLE_JOBHOLDER
    assert ineligible["W005"].outcome is Outcome.ENTITLED_WORKER


def test_run_totals_are_the_sum_of_the_workers() -> None:
    report = build(*scenario())
    assert report.calculated_employee == Decimal("195.00")
    assert report.schedule_employee == Decimal("97.00")
    assert report.difference_employee == Decimal("98.00")
    assert report.difference_employer == Decimal("147.00")


def test_cause_totals_add_up_to_the_run_difference() -> None:
    report = build(*scenario())
    assert sum((t.employee_amount for t in report.cause_totals), Decimal("0")) == (
        report.difference_employee
    )
    assert sum((t.employer_amount for t in report.cause_totals), Decimal("0")) == (
        report.difference_employer
    )
    by_cause = {t.cause: t for t in report.cause_totals}
    assert by_cause[Cause.LATE_JOINER].worker_count == 1
    assert by_cause[Cause.BACKDATED_CORRECTION].employee_amount == Decimal("-2.00")


def test_a_difference_with_no_cause_is_refused() -> None:
    calculated, schedule, explanations = scenario()
    with pytest.raises(UnexplainedDifferenceError, match=CHECK_UNEXPLAINED) as error:
        build(calculated, schedule, explanations[:1] + explanations[2:])
    assert "W003" in str(error.value)
    assert "W002" not in str(error.value)


def test_every_unexplained_worker_is_listed_at_once() -> None:
    calculated, schedule, _ = scenario()
    with pytest.raises(UnexplainedDifferenceError) as error:
        build(calculated, schedule, [])
    for worker in ("W002", "W003", "W006"):
        assert worker in str(error.value)


def test_an_explanation_that_overshoots_is_refused_too() -> None:
    calculated, schedule, explanations = scenario()
    explanations.append(expl("W001", Cause.LEAVER, "5.00", "0.00"))
    with pytest.raises(UnexplainedDifferenceError, match="W001"):
        build(calculated, schedule, explanations)


def test_an_employer_only_difference_is_caught() -> None:
    calculated, schedule, explanations = scenario()
    explanations[0] = expl("W002", Cause.LATE_JOINER, "60.00", "80.00")
    with pytest.raises(UnexplainedDifferenceError, match=r"employer 10\.00"):
        build(calculated, schedule, explanations)


def test_calculated_totals_must_tie_to_the_stored_pay_run_totals() -> None:
    calculated, schedule, explanations = scenario()
    stored = {**stored_for(calculated), "employer_pension_total": Decimal("1.00")}
    with pytest.raises(PensionTieOutError, match=CHECK_STORED) as error:
        build_reconciliation(
            RUN,
            calculated,
            schedule,
            explanations,
            stored_totals=stored,
            schedule_totals=control_for(schedule),
        )
    assert "employer" in str(error.value)


def test_stored_totals_must_carry_both_fields() -> None:
    calculated, schedule, explanations = scenario()
    with pytest.raises(PensionReconciliationError, match="no employer_pension_total"):
        build_reconciliation(
            RUN,
            calculated,
            schedule,
            explanations,
            stored_totals={"employee_pension_total": "195.00"},
            schedule_totals=control_for(schedule),
        )


def test_a_schedule_that_does_not_add_up_stops_the_reconciliation() -> None:
    calculated, schedule, explanations = scenario()
    with pytest.raises(ScheduleTotalsError):
        build_reconciliation(
            RUN,
            calculated,
            schedule,
            explanations,
            stored_totals=stored_for(calculated),
            schedule_totals=ScheduleTotals(Decimal("1.00"), Decimal("1.00")),
        )


def test_a_worker_given_twice_is_refused() -> None:
    calculated, schedule, explanations = scenario()
    with pytest.raises(PensionReconciliationError, match="W001 appears twice"):
        build([*calculated, calc("W001")], schedule, explanations)


def test_lines_from_another_run_are_refused() -> None:
    calculated, schedule, explanations = scenario()
    with pytest.raises(PensionReconciliationError, match="belongs to run PR-2026-07"):
        build(calculated, [*schedule, sched("W007", run="PR-2026-07")], explanations)


def test_an_explanation_for_a_worker_not_in_the_run_is_refused() -> None:
    calculated, schedule, explanations = scenario()
    explanations.append(expl("W999", Cause.LEAVER, "1.00", "0.00"))
    with pytest.raises(PensionReconciliationError, match="W999"):
        build(calculated, schedule, explanations)


def test_export_has_the_columns_in_order_and_a_bom() -> None:
    data = export_csv(build(*scenario()))
    assert data.startswith(b"\xef\xbb\xbf")
    header = next(csv.reader(data.decode("utf-8-sig").splitlines()))
    assert tuple(header) == EXPORT_COLUMNS


def test_export_rows_are_workers_then_causes_then_the_run_total() -> None:
    rows = export_rows(build(*scenario()))
    assert [r["row_type"] for r in rows] == ["worker"] * 6 + ["cause"] * 3 + ["run_total"]


def test_export_shows_ineligible_workers_with_their_outcome() -> None:
    rows = {r["worker_id"]: r for r in export_rows(build(*scenario())) if r["row_type"] == "worker"}
    assert rows["W004"]["assessment_outcome"] == "non_eligible_jobholder"
    assert rows["W005"]["assessment_outcome"] == "entitled_worker"
    assert rows["W004"]["status"] == "matched"


def test_export_names_the_cause_and_amounts_for_each_difference() -> None:
    rows = {r["worker_id"]: r for r in export_rows(build(*scenario())) if r["row_type"] == "worker"}
    assert rows["W006"]["causes"] == "backdated_correction"
    assert rows["W006"]["cause_detail"] == "backdated_correction=-2.00/-3.00"
    assert rows["W006"]["difference_employee"] == "-2.00"
    assert rows["W001"]["causes"] == "" and rows["W001"]["cause_detail"] == ""


def test_export_run_total_ties_to_the_stored_totals() -> None:
    calculated, schedule, explanations = scenario()
    total = export_rows(build(calculated, schedule, explanations))[-1]
    stored = stored_for(calculated)
    assert total["calculated_employee"] == f"{stored['employee_pension_total']:.2f}"
    assert total["calculated_employer"] == f"{stored['employer_pension_total']:.2f}"
    assert total["worker_count"] == "6"


ROOT = Path(__file__).resolve().parents[2]
COLUMNS_FILE = ROOT / "docs" / "handbook" / "pension-reconciliation-columns.csv"
EXAMPLE_FILE = ROOT / "docs" / "handbook" / "pension-reconciliation-example.csv"


def example_bytes() -> bytes:
    """The worked example: the export of the six-worker scenario."""
    return export_csv(build(*scenario()))


def test_columns_file_matches_the_export_columns() -> None:
    with COLUMNS_FILE.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert [r["column"] for r in rows] == list(EXPORT_COLUMNS)
    assert [int(r["position"]) for r in rows] == list(range(1, len(EXPORT_COLUMNS) + 1))


def test_worked_example_is_what_the_report_produces() -> None:
    text = EXAMPLE_FILE.read_bytes().decode("utf-8-sig")
    expected = "\n".join(text.splitlines()) + "\n"
    assert example_bytes().decode("utf-8-sig") == expected


def test_offsetting_explanations_leave_a_worker_matched() -> None:
    result = reconcile_worker(
        "W1",
        calc("W1"),
        sched("W1"),
        [
            expl("W1", Cause.LEAVER, "10.00", "0.00"),
            expl("W1", Cause.PROVIDER_ADJUSTMENT, "-10.00", "0.00"),
        ],
    )
    assert result.status == "matched"
    assert [c.cause for c in result.causes] == [Cause.LEAVER, Cause.PROVIDER_ADJUSTMENT]
    assert result.unexplained_employee == Decimal("0.00")
