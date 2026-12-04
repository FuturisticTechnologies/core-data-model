"""Statutory pay recovery and compensation report per pay run (SNOV-443).

One group per acceptance criterion on the ticket:

* Totals reconcile to the statutory payment evidence in the payroll ledger.
* A run with no statutory payments shows zero rather than an empty report.
* Recovery and compensation figures trace to the rates used to calculate them.

Plus the rules the report depends on: drill-through adds back to the totals,
duplicate and foreign payments are refused, and the EPS rows are fixed-format.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from app.core.statutory_pay_run_report import (
    EPS_COLUMNS,
    SCHEME_ORDER,
    LedgerReconciliationError,
    PayRunReportError,
    Scheme,
    StatutoryPayment,
    assert_reconciled,
    build_pay_run_report,
    eps_handoff_rows,
    reconcile_to_ledger,
)

RUN = "run-2026-06-01"
PERIOD = date(2026, 6, 1)


def payment(
    payment_id: str,
    scheme: Scheme,
    amount: str,
    worker: str = "W1",
    run: str = RUN,
    on: date = PERIOD,
) -> StatutoryPayment:
    return StatutoryPayment(
        payment_id=payment_id,
        pay_run_id=run,
        worker_id=worker,
        scheme=scheme,
        amount=Decimal(amount),
        period_date=on,
    )


@pytest.fixture
def busy_run() -> list[StatutoryPayment]:
    return [
        payment("p1", Scheme.SSP, "120.00", worker="W1"),
        payment("p2", Scheme.SSP, "240.00", worker="W2"),
        payment("p3", Scheme.SMP, "1000.00", worker="W3"),
        payment("p4", Scheme.SMP, "500.50", worker="W3", on=date(2026, 7, 6)),
        payment("p5", Scheme.SPP, "250.00", worker="W4"),
    ]


# --- Criterion: a run with no statutory payments shows zero -------------------


def test_empty_run_reports_every_scheme_at_zero() -> None:
    report = build_pay_run_report(RUN, [], small_employer=True)

    assert [s.scheme for s in report.schemes] == list(SCHEME_ORDER)
    for totals in report.schemes:
        assert totals.payment_count == 0
        assert totals.worker_count == 0
        assert totals.statutory_paid == Decimal("0.00")
        assert totals.recoverable == Decimal("0.00")
        assert totals.compensation == Decimal("0.00")
        assert totals.claimable == Decimal("0.00")
    assert report.lines == ()
    assert report.statutory_paid == Decimal("0.00")
    assert report.claimable == Decimal("0.00")


def test_empty_run_still_hands_off_three_eps_rows_of_zeros() -> None:
    rows = eps_handoff_rows(build_pay_run_report(RUN, [], small_employer=False))

    assert len(rows) == 3
    assert all(row["statutory_paid"] == "0.00" for row in rows)
    assert all(row["total_claimable"] == "0.00" for row in rows)


def test_scheme_with_no_payments_is_zero_while_others_are_not() -> None:
    report = build_pay_run_report(RUN, [payment("p1", Scheme.SMP, "100.00")], small_employer=True)

    ssp = report.scheme(Scheme.SSP)
    assert ssp.payment_count == 0
    assert ssp.statutory_paid == Decimal("0.00")
    assert report.scheme(Scheme.SMP).statutory_paid == Decimal("100.00")


# --- Criterion: totals reconcile to the ledger's statutory evidence -----------


def test_report_ties_to_matching_ledger_control_totals(busy_run: list[StatutoryPayment]) -> None:
    report = build_pay_run_report(RUN, busy_run, small_employer=True)
    ledger = {"SSP": Decimal("360.00"), "SMP": Decimal("1500.50"), "SPP": Decimal("250.00")}

    assert reconcile_to_ledger(report, ledger) == []
    assert_reconciled(report, ledger)


def test_one_penny_difference_from_ledger_is_reported(busy_run: list[StatutoryPayment]) -> None:
    report = build_pay_run_report(RUN, busy_run, small_employer=True)
    ledger = {"SSP": Decimal("360.00"), "SMP": Decimal("1500.49"), "SPP": Decimal("250.00")}

    mismatches = reconcile_to_ledger(report, ledger)

    assert len(mismatches) == 1
    assert mismatches[0].scheme is Scheme.SMP
    assert mismatches[0].difference == Decimal("0.01")
    with pytest.raises(LedgerReconciliationError, match="SMP statutory paid"):
        assert_reconciled(report, ledger)


def test_ledger_missing_a_scheme_fails_rather_than_passing() -> None:
    report = build_pay_run_report(RUN, [], small_employer=True)

    with pytest.raises(LedgerReconciliationError, match="missing for: SPP"):
        reconcile_to_ledger(report, {"SSP": Decimal("0.00"), "SMP": Decimal("0.00")})


def test_ledger_unknown_scheme_is_refused() -> None:
    report = build_pay_run_report(RUN, [], small_employer=True)

    with pytest.raises(LedgerReconciliationError, match="unknown ledger scheme"):
        reconcile_to_ledger(
            report,
            {"SSP": Decimal("0.00"), "SMP": Decimal("0.00"), "SPP": Decimal("0.00"), "ZZZ": 0},
        )


def test_ledger_float_control_total_is_refused() -> None:
    report = build_pay_run_report(RUN, [], small_employer=True)

    with pytest.raises(ValueError):
        reconcile_to_ledger(
            report,
            {"SSP": 0.0, "SMP": Decimal("0.00"), "SPP": Decimal("0.00")},  # type: ignore[dict-item]
        )


# --- Criterion: figures trace to the rates used -------------------------------


def test_every_recovery_line_cites_the_rate_it_used(busy_run: list[StatutoryPayment]) -> None:
    report = build_pay_run_report(RUN, busy_run, small_employer=True)

    smp_lines = [line for line in report.lines if line.scheme is Scheme.SMP]
    assert smp_lines, "expected SMP drill-through lines"
    for line in smp_lines:
        assert line.recovery_rate_code == "SMP_RECOVERY_PERCENT"
        assert line.recovery_percent == Decimal("92")
        assert line.compensation_rate_code == "SMP_COMPENSATION_PERCENT"
        assert line.compensation_percent == Decimal("3")


def test_ssp_lines_cite_no_rate_and_recover_nothing(busy_run: list[StatutoryPayment]) -> None:
    report = build_pay_run_report(RUN, busy_run, small_employer=True)

    ssp_lines = [line for line in report.lines if line.scheme is Scheme.SSP]
    assert ssp_lines
    for line in ssp_lines:
        assert line.recoverable == Decimal("0.00")
        assert line.compensation == Decimal("0.00")
        assert line.recovery_rate_code is None
        assert line.compensation_rate_code is None


def test_non_small_employer_lines_cite_no_compensation_rate(
    busy_run: list[StatutoryPayment],
) -> None:
    report = build_pay_run_report(RUN, busy_run, small_employer=False)

    assert report.compensation == Decimal("0.00")
    for line in report.lines:
        assert line.compensation_rate_code is None


def test_rate_is_the_one_in_force_on_each_payment_period() -> None:
    # The 2026-07-06 payment is still within 2026/27, so it uses the same
    # rate; a 2025/26 payment must cite the 2025/26 row.
    report = build_pay_run_report(
        RUN,
        [
            payment("old", Scheme.SMP, "100.00", on=date(2025, 5, 1)),
            payment("new", Scheme.SMP, "100.00", on=date(2026, 6, 1)),
        ],
        small_employer=True,
    )
    by_id = {line.payment_id: line for line in report.lines}

    assert by_id["old"].recovery_rate_code == "SMP_RECOVERY_PERCENT"
    assert by_id["old"].recoverable == Decimal("92.00")
    assert by_id["new"].recoverable == Decimal("92.00")


def test_payment_outside_seeded_rates_fails_the_whole_report() -> None:
    from app.core.statutory_recovery import MissingRecoveryRateError

    with pytest.raises(MissingRecoveryRateError):
        build_pay_run_report(
            RUN,
            [payment("future", Scheme.SMP, "100.00", on=date(2027, 4, 6))],
            small_employer=True,
        )


# --- Rule: drill-through adds back to the totals ------------------------------


def test_drill_through_lines_sum_to_scheme_totals(busy_run: list[StatutoryPayment]) -> None:
    report = build_pay_run_report(RUN, busy_run, small_employer=True)

    for totals in report.schemes:
        lines = [line for line in report.lines if line.scheme is totals.scheme]
        assert sum(line.amount for line in lines) == totals.statutory_paid
        assert sum(line.recoverable for line in lines) == totals.recoverable
        assert sum(line.compensation for line in lines) == totals.compensation
        assert totals.payment_count == len(lines)


def test_worker_count_is_distinct_workers(busy_run: list[StatutoryPayment]) -> None:
    report = build_pay_run_report(RUN, busy_run, small_employer=True)

    # W3 has two SMP payments; they count as one worker.
    assert report.scheme(Scheme.SMP).payment_count == 2
    assert report.scheme(Scheme.SMP).worker_count == 1
    assert report.scheme(Scheme.SSP).worker_count == 2


def test_run_totals_equal_sum_of_schemes(busy_run: list[StatutoryPayment]) -> None:
    report = build_pay_run_report(RUN, busy_run, small_employer=True)

    assert report.statutory_paid == Decimal("2110.50")
    assert report.recoverable == sum(t.recoverable for t in report.schemes)
    assert report.claimable == report.recoverable + report.compensation


def test_lines_are_in_stable_order_regardless_of_input_order(
    busy_run: list[StatutoryPayment],
) -> None:
    forward = build_pay_run_report(RUN, busy_run, small_employer=True)
    reverse = build_pay_run_report(RUN, list(reversed(busy_run)), small_employer=True)

    assert forward.lines == reverse.lines
    assert forward.schemes == reverse.schemes


# --- Rule: refuse what would be counted wrongly -------------------------------


def test_payment_for_another_run_is_refused() -> None:
    with pytest.raises(PayRunReportError, match="belongs to run"):
        build_pay_run_report(
            RUN,
            [payment("p1", Scheme.SMP, "100.00", run="run-other")],
            small_employer=True,
        )


def test_duplicate_payment_id_is_refused() -> None:
    with pytest.raises(PayRunReportError, match="duplicate payment id p1"):
        build_pay_run_report(
            RUN,
            [payment("p1", Scheme.SMP, "100.00"), payment("p1", Scheme.SMP, "100.00")],
            small_employer=True,
        )


def test_negative_payment_is_refused() -> None:
    with pytest.raises(PayRunReportError, match="reversals belong in the ledger"):
        payment("p1", Scheme.SMP, "-10.00")


def test_unknown_scheme_is_refused() -> None:
    with pytest.raises(PayRunReportError, match="unknown statutory scheme"):
        StatutoryPayment(
            payment_id="p1",
            pay_run_id=RUN,
            worker_id="W1",
            scheme="CSP",  # type: ignore[arg-type]
            amount=Decimal("10.00"),
            period_date=PERIOD,
        )


def test_blank_identifiers_are_refused() -> None:
    with pytest.raises(PayRunReportError, match="worker_id"):
        StatutoryPayment(
            payment_id="p1",
            pay_run_id=RUN,
            worker_id="  ",
            scheme=Scheme.SMP,
            amount=Decimal("10.00"),
            period_date=PERIOD,
        )


# --- EPS handoff --------------------------------------------------------------


def test_eps_rows_use_fixed_columns_and_two_place_amounts(
    busy_run: list[StatutoryPayment],
) -> None:
    rows = eps_handoff_rows(build_pay_run_report(RUN, busy_run, small_employer=True))

    assert [row["scheme"] for row in rows] == ["SSP", "SMP", "SPP"]
    for row in rows:
        assert tuple(row.keys()) == EPS_COLUMNS
        assert row["pay_run_id"] == RUN
    smp = next(row for row in rows if row["scheme"] == "SMP")
    assert smp["statutory_paid"] == "1500.50"
    assert smp["recoverable_amount"] == "1380.46"
    assert smp["compensation_amount"] == "45.02"
    assert smp["total_claimable"] == "1425.48"
