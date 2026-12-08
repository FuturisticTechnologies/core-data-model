"""Employer payroll summary, liabilities and year-to-date dashboard (SNOV-448).

Tests for ``app.core.employer_payroll_dashboard``: the derived measures and
liabilities, tenant scoping, the tie-out to stored run totals and ledger evidence,
zero rows for pay periods with no run, the three filters, year to date per worker
and for the workforce, and the export.
"""
from __future__ import annotations

import csv
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from app.core.employer_payroll_dashboard import (
    CHECK_LEDGER,
    CHECK_STORED,
    EXPORT_COLUMNS,
    NO_COST_CENTRE,
    Dashboard,
    DashboardError,
    DashboardTieOutError,
    Filters,
    LedgerMismatchError,
    PayPeriod,
    PayRun,
    RunLine,
    TenantScopeError,
    Totals,
    build_dashboard,
    export_csv,
    export_rows,
    period_rows,
    reconcile_to_ledger,
    require_tenant,
    sum_totals,
    tie_out_run,
)

TENANT = "T-1"
OTHER_TENANT = "T-2"
TAX_YEAR = "2026/27"
D = Decimal


def line(
    run: str,
    employee: str,
    gross: str,
    tax: str,
    ni: str,
    employer_ni: str,
    *,
    other: str = "0",
    centre: str = "CC1",
    tenant: str = TENANT,
) -> RunLine:
    net = D(gross) - D(tax) - D(ni) - D(other)
    return RunLine(
        tenant_id=tenant,
        pay_run_id=run,
        employee_id=employee,
        gross_pay=D(gross),
        income_tax=D(tax),
        employee_ni=D(ni),
        employer_ni=D(employer_ni),
        net_pay=net,
        other_deductions=D(other),
        cost_centre=centre,
    )


def make_run(
    run_id: str,
    period_id: str,
    lines: list[RunLine],
    *,
    frequency: str = "monthly",
    tenant: str = TENANT,
    tax_year: str = TAX_YEAR,
) -> PayRun:
    totals = sum_totals(item.totals for item in lines)
    return PayRun(
        tenant_id=tenant,
        pay_run_id=run_id,
        period_id=period_id,
        pay_frequency=frequency,
        tax_year=tax_year,
        stored=totals,
        stored_employer_cost=totals.employer_cost,
    )


def test_derived_measures_and_liabilities() -> None:
    totals = Totals(D("3000.00"), D("400.00"), D("250.00"), D("300.00"), D("2350.00"))
    assert totals.employer_cost == D("3300.00")
    assert totals.hmrc_liability == D("950.00")
    assert totals.payable_to_workers == D("2350.00")


def test_totals_add_and_an_empty_sum_is_zero() -> None:
    a = Totals(D("1.00"), D("0.10"), D("0.20"), D("0.30"), D("0.70"))
    assert (a + a).gross_pay == D("2.00")
    assert sum_totals([]) == Totals()
    assert Totals().hmrc_liability == D("0.00")


def test_net_pay_must_equal_gross_less_tax_ni_and_other_deductions() -> None:
    with pytest.raises(DashboardError, match="not net"):
        RunLine(TENANT, "R1", "E1", D("3000"), D("400"), D("250"), D("300"), D("2000"))


def test_other_deductions_are_part_of_the_net_identity() -> None:
    row = line("R1", "E1", "3000.00", "400.00", "250.00", "300.00", other="100.00")
    assert row.net_pay == D("2250.00")


def test_floats_are_refused() -> None:
    with pytest.raises(DashboardError, match="float"):
        RunLine(TENANT, "R1", "E1", 3000.0, D("0"), D("0"), D("0"), D("3000"))  # type: ignore[arg-type]


def test_a_missing_figure_is_an_error_not_zero() -> None:
    with pytest.raises(DashboardError, match="gross_pay is missing"):
        RunLine(TENANT, "R1", "E1", None, D("0"), D("0"), D("0"), D("0"))  # type: ignore[arg-type]


def test_a_line_with_no_cost_centre_is_still_counted() -> None:
    row = line("R1", "E1", "10.00", "0", "0", "0", centre="  ")
    assert row.cost_centre == NO_COST_CENTRE


def test_a_period_cannot_end_before_it_starts() -> None:
    with pytest.raises(DashboardError, match="ends before it starts"):
        PayPeriod("M01", TAX_YEAR, date(2026, 5, 5), date(2026, 4, 6))


def test_data_for_another_tenant_is_refused_not_skipped() -> None:
    mine = make_run("R1", "M01", [line("R1", "E1", "10.00", "0", "0", "0")])
    theirs = make_run(
        "R9", "M01", [line("R9", "E9", "99.00", "0", "0", "0", tenant=OTHER_TENANT)],
        tenant=OTHER_TENANT,
    )
    require_tenant(TENANT, [mine], [])
    with pytest.raises(TenantScopeError, match="other tenant"):
        require_tenant(TENANT, [mine, theirs], [])


def test_a_stray_line_is_refused_even_when_its_run_is_not() -> None:
    mine = make_run("R1", "M01", [line("R1", "E1", "10.00", "0", "0", "0")])
    stray = line("R1", "E9", "5.00", "0", "0", "0", tenant=OTHER_TENANT)
    with pytest.raises(TenantScopeError):
        require_tenant(TENANT, [mine], [stray])


def test_a_run_that_adds_up_ties_out() -> None:
    lines = [
        line("R1", "E1", "3000.00", "400.00", "250.00", "300.00"),
        line("R1", "E2", "2000.00", "200.00", "150.00", "180.00"),
    ]
    tie_out_run(make_run("R1", "M01", lines), lines)


def test_a_run_whose_lines_do_not_add_up_is_refused_naming_the_measure() -> None:
    lines = [line("R1", "E1", "3000.00", "400.00", "250.00", "300.00")]
    run = make_run("R1", "M01", lines)
    short = [line("R1", "E1", "2999.99", "399.99", "250.00", "300.00")]
    with pytest.raises(DashboardTieOutError, match=CHECK_STORED) as error:
        tie_out_run(run, short)
    assert "gross_pay" in str(error.value) and "income_tax" in str(error.value)
    assert "net_pay" not in str(error.value)


def test_a_wrong_stored_employer_cost_is_caught() -> None:
    lines = [line("R1", "E1", "3000.00", "400.00", "250.00", "300.00")]
    good = make_run("R1", "M01", lines)
    bad = PayRun(
        TENANT, "R1", "M01", "monthly", TAX_YEAR, good.stored, good.stored_employer_cost + D("1")
    )
    with pytest.raises(DashboardTieOutError, match="employer_cost"):
        tie_out_run(bad, lines)


def test_a_run_with_no_lines_ties_out_only_if_it_stores_zero() -> None:
    tie_out_run(make_run("R1", "M01", []), [])
    stored = Totals(gross_pay=D("1.00"), net_pay=D("1.00"))
    with pytest.raises(DashboardTieOutError):
        tie_out_run(PayRun(TENANT, "R1", "M01", "monthly", TAX_YEAR, stored, D("1.00")), [])


def _ledger(run: PayRun) -> dict[str, Decimal]:
    return {
        "gross_pay": run.stored.gross_pay,
        "income_tax": run.stored.income_tax,
        "employee_ni": run.stored.employee_ni,
        "employer_ni": run.stored.employer_ni,
        "net_pay": run.stored.net_pay,
    }


def test_a_run_that_matches_the_ledger_passes() -> None:
    run = make_run("R1", "M01", [line("R1", "E1", "3000.00", "400.00", "250.00", "300.00")])
    reconcile_to_ledger(run, _ledger(run))


def test_a_ledger_difference_is_refused_naming_the_measure() -> None:
    run = make_run("R1", "M01", [line("R1", "E1", "3000.00", "400.00", "250.00", "300.00")])
    ledger = {**_ledger(run), "employee_ni": D("249.99")}
    with pytest.raises(LedgerMismatchError, match=CHECK_LEDGER) as error:
        reconcile_to_ledger(run, ledger)
    assert "employee_ni" in str(error.value) and "income_tax" not in str(error.value)


def test_a_measure_missing_from_the_ledger_is_an_error_not_agreement() -> None:
    run = make_run("R1", "M01", [line("R1", "E1", "3000.00", "400.00", "250.00", "300.00")])
    ledger = _ledger(run)
    del ledger["net_pay"]
    with pytest.raises(LedgerMismatchError, match="no net_pay"):
        reconcile_to_ledger(run, ledger)


def tax_year_periods() -> list[PayPeriod]:
    months = [(2026, m) for m in range(4, 13)] + [(2027, m) for m in range(1, 4)]
    periods = []
    for index, (year, month) in enumerate(months, start=1):
        end_year, end_month = (year + 1, 1) if month == 12 else (year, month + 1)
        periods.append(
            PayPeriod(f"M{index:02d}", TAX_YEAR, date(year, month, 6), date(end_year, end_month, 5))
        )
    return periods


def test_every_period_gets_a_row_and_those_without_a_run_are_zero() -> None:
    periods = tax_year_periods()
    run = make_run("R1", "M01", [line("R1", "E1", "3000.00", "400.00", "250.00", "300.00")])
    lines = {"R1": [line("R1", "E1", "3000.00", "400.00", "250.00", "300.00")]}
    rows = period_rows(periods, {"M01": [run]}, lines)
    assert [r.period_id for r in rows] == [f"M{i:02d}" for i in range(1, 13)]
    assert rows[0].totals.gross_pay == D("3000.00")
    for row in rows[1:]:
        assert row.run_ids == ()
        assert row.totals == Totals()


def test_two_runs_in_one_period_are_summed() -> None:
    periods = tax_year_periods()[:1]
    a = [line("R1", "E1", "1000.00", "100.00", "50.00", "60.00")]
    b = [line("R2", "E1", "500.00", "50.00", "25.00", "30.00")]
    runs = {"M01": [make_run("R2", "M01", b), make_run("R1", "M01", a)]}
    row = period_rows(periods, runs, {"R1": a, "R2": b})[0]
    assert row.run_ids == ("R1", "R2")
    assert row.totals.gross_pay == D("1500.00")


def test_a_cost_centre_filter_keeps_only_that_centres_lines() -> None:
    periods = tax_year_periods()[:1]
    lines = [
        line("R1", "E1", "1000.00", "100.00", "50.00", "60.00", centre="CC1"),
        line("R1", "E2", "400.00", "40.00", "20.00", "24.00", centre="CC2"),
    ]
    run = make_run("R1", "M01", lines)
    row = period_rows(periods, {"M01": [run]}, {"R1": lines}, cost_centre="CC2")[0]
    assert row.totals.gross_pay == D("400.00")
    empty = period_rows(periods, {"M01": [run]}, {"R1": lines}, cost_centre="CC9")[0]
    assert empty.totals == Totals()
    assert empty.run_ids == ("R1",)


def scenario() -> tuple[list[PayRun], list[RunLine]]:
    """Three monthly runs (M01 to M03), plus a weekly run in M02. M04 onwards have no run."""
    r1 = [
        line("R1", "E1", "3000.00", "400.00", "250.00", "300.00"),
        line("R1", "E2", "2000.00", "200.00", "150.00", "180.00"),
        line("R1", "E3", "2500.00", "300.00", "200.00", "240.00", centre="CC2"),
    ]
    r2 = [
        line("R2", "E1", "3000.00", "400.00", "250.00", "300.00", other="100.00"),
        line("R2", "E2", "2000.00", "200.00", "150.00", "180.00"),
        line("R2", "E3", "2500.00", "300.00", "200.00", "240.00", centre="CC2"),
    ]
    r3 = [
        line("R3", "E1", "3000.00", "400.00", "250.00", "300.00"),
        line("R3", "E2", "2000.00", "200.00", "150.00", "180.00"),
    ]
    rw = [line("RW", "E4", "500.00", "40.00", "30.00", "35.00", centre="CC3")]
    runs = [
        make_run("R1", "M01", r1),
        make_run("R2", "M02", r2),
        make_run("RW", "M02", rw, frequency="weekly"),
        make_run("R3", "M03", r3),
    ]
    return runs, [*r1, *r2, *r3, *rw]


def dashboard(filters: Filters | None = None, **kwargs: object) -> Dashboard:
    runs, lines = scenario()
    return build_dashboard(
        TENANT,
        TAX_YEAR,
        tax_year_periods(),
        runs,
        lines,
        filters=filters,
        **kwargs,  # type: ignore[arg-type]
    )


def test_all_twelve_periods_are_shown_and_empty_ones_are_zero() -> None:
    result = dashboard()
    assert len(result.periods) == 12
    assert result.periods[3].period_id == "M04"
    assert result.periods[3].totals == Totals()
    assert result.periods[3].run_ids == ()


def test_period_totals_workers_and_year_to_date_all_agree() -> None:
    result = dashboard()
    assert sum_totals(p.totals for p in result.periods) == result.ytd
    assert sum_totals(w.totals for w in result.workers) == result.ytd


def test_year_to_date_per_worker() -> None:
    workers = {w.employee_id: w for w in dashboard().workers}
    assert sorted(workers) == ["E1", "E2", "E3", "E4"]
    assert workers["E1"].totals.gross_pay == D("9000.00")
    assert workers["E1"].totals.net_pay == D("6950.00")
    assert workers["E3"].totals.gross_pay == D("5000.00")
    assert workers["E3"].cost_centres == ("CC2",)


def test_a_period_with_two_runs_lists_both() -> None:
    assert dashboard().periods[1].run_ids == ("R2", "RW")


def test_another_tenants_run_is_refused() -> None:
    runs, lines = scenario()
    runs.append(make_run("RX", "M01", [], tenant=OTHER_TENANT))
    with pytest.raises(TenantScopeError):
        build_dashboard(TENANT, TAX_YEAR, tax_year_periods(), runs, lines)


def test_a_run_that_does_not_tie_stops_the_dashboard_even_under_a_filter() -> None:
    runs, lines = scenario()
    lines[0] = line("R1", "E1", "3001.00", "400.00", "250.00", "300.00")
    with pytest.raises(DashboardTieOutError, match="R1 gross_pay"):
        build_dashboard(
            TENANT, TAX_YEAR, tax_year_periods(), runs, lines, filters=Filters(cost_centre="CC2")
        )


def test_a_year_with_no_runs_is_twelve_zero_rows() -> None:
    result = build_dashboard(TENANT, TAX_YEAR, tax_year_periods(), [], [])
    assert len(result.periods) == 12
    assert all(p.totals == Totals() for p in result.periods)
    assert result.ytd == Totals()


def test_period_filter_shows_one_period_and_year_to_date_as_at_it() -> None:
    result = dashboard(Filters(period_id="M02"))
    assert [p.period_id for p in result.periods] == ["M02"]
    assert result.as_at_period_id == "M02"
    assert result.ytd.gross_pay == D("15500.00")
    assert result.periods[0].totals.gross_pay == D("8000.00")


def test_pay_frequency_filter_leaves_out_other_frequency_runs() -> None:
    result = dashboard(Filters(pay_frequency="Monthly"))
    assert result.ytd.gross_pay == D("20000.00")
    assert result.periods[1].run_ids == ("R2",)
    assert "E4" not in {w.employee_id for w in result.workers}


def test_cost_centre_filter_narrows_every_view() -> None:
    result = dashboard(Filters(cost_centre="CC1"))
    assert result.ytd.gross_pay == D("15000.00")
    assert result.ytd.employer_ni == D("1440.00")
    assert result.ytd.net_pay == D("11900.00")
    assert {w.employee_id for w in result.workers} == {"E1", "E2"}
    assert sum_totals(p.totals for p in result.periods) == result.ytd


def test_filters_combine() -> None:
    result = dashboard(Filters(cost_centre="CC1", pay_frequency="monthly", period_id="M01"))
    assert result.ytd.gross_pay == D("5000.00")


def test_an_unknown_pay_period_filter_is_an_error() -> None:
    with pytest.raises(DashboardError, match="unknown pay period M99"):
        dashboard(Filters(period_id="M99"))


def test_ledger_evidence_must_cover_every_run() -> None:
    runs, lines = scenario()
    ledger = {run.pay_run_id: _ledger(run) for run in runs if run.pay_run_id != "R3"}
    with pytest.raises(LedgerMismatchError, match="no ledger evidence for run R3"):
        build_dashboard(TENANT, TAX_YEAR, tax_year_periods(), runs, lines, ledger_totals=ledger)


def test_a_dashboard_that_ties_to_the_ledger_says_so() -> None:
    runs, lines = scenario()
    ledger = {run.pay_run_id: _ledger(run) for run in runs}
    checked = build_dashboard(
        TENANT, TAX_YEAR, tax_year_periods(), runs, lines, ledger_totals=ledger
    )
    assert checked.ledger_checked
    assert not dashboard().ledger_checked


def test_a_ledger_difference_stops_the_dashboard() -> None:
    runs, lines = scenario()
    ledger = {run.pay_run_id: _ledger(run) for run in runs}
    ledger["R2"]["net_pay"] += D("0.01")
    with pytest.raises(LedgerMismatchError, match="R2 net_pay"):
        build_dashboard(TENANT, TAX_YEAR, tax_year_periods(), runs, lines, ledger_totals=ledger)


def test_run_in_another_tax_year_or_unknown_period_is_refused() -> None:
    runs, lines = scenario()
    odd = make_run("RZ", "M01", [], tax_year="2025/26")
    with pytest.raises(DashboardError, match="tax year 2025/26"):
        build_dashboard(TENANT, TAX_YEAR, tax_year_periods(), [*runs, odd], lines)
    lost = make_run("RZ", "M99", [])
    with pytest.raises(DashboardError, match="unknown period M99"):
        build_dashboard(TENANT, TAX_YEAR, tax_year_periods(), [*runs, lost], lines)


def test_duplicate_run_and_orphan_line_are_refused() -> None:
    runs, lines = scenario()
    with pytest.raises(DashboardError, match="given twice"):
        build_dashboard(TENANT, TAX_YEAR, tax_year_periods(), [*runs, runs[0]], lines)
    with pytest.raises(DashboardError, match="unknown run R404"):
        build_dashboard(
            TENANT,
            TAX_YEAR,
            tax_year_periods(),
            runs,
            [*lines, line("R404", "E1", "1.00", "0", "0", "0")],
        )


def test_export_has_the_columns_in_order_and_a_bom() -> None:
    data = export_csv(dashboard())
    assert data.startswith(b"\xef\xbb\xbf")
    header = next(csv.reader(data.decode("utf-8-sig").splitlines()))
    assert tuple(header) == EXPORT_COLUMNS


def test_export_rows_are_periods_then_the_year_to_date_then_workers() -> None:
    rows = export_rows(dashboard())
    assert [r["row_type"] for r in rows] == ["period"] * 12 + ["ytd_total"] + ["ytd_worker"] * 4


def test_every_export_row_names_the_tenant_and_tax_year() -> None:
    for row in export_rows(dashboard()):
        assert row["tenant_id"] == TENANT and row["tax_year"] == TAX_YEAR


def test_an_empty_period_is_a_row_of_zeros_not_blanks() -> None:
    row = export_rows(dashboard())[3]
    assert row["period_id"] == "M04" and row["run_count"] == "0"
    assert row["gross_pay"] == "0.00" and row["hmrc_liability"] == "0.00"


def test_year_to_date_is_as_at_the_latest_period_with_a_run() -> None:
    result = dashboard()
    assert result.as_at_period_id == "M03"
    assert result.ytd.gross_pay == D("20500.00")
    assert result.ytd.income_tax == D("2440.00")
    assert result.ytd.employee_ni == D("1630.00")
    assert result.ytd.employer_ni == D("1955.00")
    assert result.ytd.net_pay == D("16330.00")
    assert result.ytd.employer_cost == D("22455.00")
    assert result.ytd.hmrc_liability == D("6025.00")
    assert result.ytd.payable_to_workers == D("16330.00")


def test_a_frequency_with_no_runs_shows_zero_everywhere() -> None:
    result = dashboard(Filters(pay_frequency="fortnightly"))
    assert result.ytd == Totals()
    assert result.workers == ()
    assert len(result.periods) == 12
    assert result.as_at_period_id == "M01"


def test_export_year_to_date_row_carries_the_liabilities() -> None:
    row = export_rows(dashboard())[12]
    assert row["row_type"] == "ytd_total" and row["period_id"] == "M03"
    assert row["employer_cost"] == "22455.00"
    assert row["hmrc_liability"] == "6025.00"
    assert row["payable_to_workers"] == "16330.00"


ROOT = Path(__file__).resolve().parents[2]
COLUMNS_FILE = ROOT / "docs" / "handbook" / "employer-payroll-dashboard-columns.csv"
EXAMPLE_FILE = ROOT / "docs" / "handbook" / "employer-payroll-dashboard-example.csv"


def example_bytes() -> bytes:
    """The worked example: the dashboard for the scenario as at period M03."""
    return export_csv(dashboard())


def test_columns_file_matches_the_export_columns() -> None:
    with COLUMNS_FILE.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert [r["column"] for r in rows] == list(EXPORT_COLUMNS)
    assert [int(r["position"]) for r in rows] == list(range(1, len(EXPORT_COLUMNS) + 1))


def test_worked_example_is_what_the_dashboard_produces() -> None:
    text = EXAMPLE_FILE.read_bytes().decode("utf-8-sig")
    expected = "\n".join(text.splitlines()) + "\n"
    assert example_bytes().decode("utf-8-sig") == expected
