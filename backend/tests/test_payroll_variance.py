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
    EXPORT_COLUMNS,
    Cause,
    Measure,
    PayRun,
    RunLine,
    Status,
    VarianceError,
    VarianceReport,
    VarianceTieOutError,
    build_variance_report,
    comparable_history,
    employee_baseline,
    employee_variance,
    export_csv,
    export_rows,
    is_flagged,
    likely_causes,
    measure_variance,
    require_threshold,
    variance_percent,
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


def test_variance_percent_is_none_for_a_zero_baseline() -> None:
    assert variance_percent(Decimal("100.00"), Decimal("0.00")) is None


def test_variance_percent_is_relative_to_the_baseline() -> None:
    assert variance_percent(Decimal("200.00"), Decimal("2000.00")) == Decimal("10.00")
    assert variance_percent(Decimal("-500.00"), Decimal("2000.00")) == Decimal("-25.00")


def test_baseline_is_the_average_of_the_baseline_lines() -> None:
    baseline = [
        line("R-07", "E1", "2000.00", "400.00"),
        line("R-06", "E1", "2100.00", "420.00"),
        line("R-05", "E1", "2200.00", "440.00"),
    ]
    current = line("R-08", "E1", "2310.00", "462.00")
    result = measure_variance(Measure.GROSS, current, baseline, Decimal("10"))
    assert result.baseline == Decimal("2100.00")
    assert result.amount == Decimal("210.00")
    assert result.percent == Decimal("10.00")


def test_baseline_average_rounds_to_the_penny() -> None:
    baseline = [
        line("R-07", "E1", "1000.00", "0"),
        line("R-06", "E1", "1000.00", "0"),
        line("R-05", "E1", "1000.01", "0"),
    ]
    result = measure_variance(Measure.GROSS, baseline[0], baseline, Decimal("10"))
    assert result.baseline == Decimal("1000.00")


def test_measure_variance_needs_a_baseline() -> None:
    with pytest.raises(VarianceError, match="no baseline"):
        measure_variance(
            Measure.NET, line("R-08", "E1", "1.00", "0"), [], DEFAULT_THRESHOLD_PERCENT
        )


def test_threshold_must_be_a_non_negative_decimal() -> None:
    assert require_threshold("12.5") == Decimal("12.5")
    with pytest.raises(VarianceError, match="float"):
        require_threshold(10.0)
    with pytest.raises(VarianceError, match="non-negative"):
        require_threshold(Decimal("-1"))
    with pytest.raises(VarianceError, match="not a threshold"):
        require_threshold("ten")


def test_pay_from_a_zero_baseline_is_flagged() -> None:
    assert is_flagged(Decimal("50.00"), None, Decimal("10"))
    assert not is_flagged(Decimal("0.00"), None, Decimal("10"))


def test_a_movement_well_over_the_threshold_is_flagged_either_way() -> None:
    assert is_flagged(Decimal("500.00"), Decimal("25.00"), Decimal("10"))
    assert is_flagged(Decimal("-500.00"), Decimal("-25.00"), Decimal("10"))
    assert not is_flagged(Decimal("20.00"), Decimal("1.00"), Decimal("10"))


def test_no_cause_when_nothing_changed() -> None:
    baseline = [line(rid, "E1", "2000.00", "400.00") for rid in ("R-07", "R-06", "R-05")]
    assert likely_causes(line("R-08", "E1", "2000.00", "400.00"), baseline) == ()


def test_statutory_payment_starting_is_a_cause() -> None:
    baseline = [line(rid, "E1", "2000.00", "400.00") for rid in ("R-07", "R-06", "R-05")]
    current = line("R-08", "E1", "2000.00", "400.00", statutory="450.00")
    assert likely_causes(current, baseline) == (Cause.STATUTORY_PAYMENT,)


def test_statutory_payment_stopping_is_a_cause() -> None:
    baseline = [
        line(rid, "E1", "2000.00", "400.00", statutory="450.00") for rid in ("R-07", "R-06")
    ]
    baseline.append(line("R-05", "E1", "2000.00", "400.00"))
    assert likely_causes(line("R-08", "E1", "2000.00", "400.00"), baseline) == (
        Cause.STATUTORY_PAYMENT,
    )


def test_continuing_statutory_payment_is_not_a_cause() -> None:
    baseline = [
        line(rid, "E1", "2000.00", "400.00", statutory="450.00") for rid in ("R-07", "R-06")
    ]
    current = line("R-08", "E1", "2000.00", "400.00", statutory="450.00")
    assert likely_causes(current, baseline) == ()


def test_tax_code_change_is_compared_with_the_latest_baseline_line() -> None:
    baseline = [
        line("R-07", "E1", "2000.00", "400.00", tax_code="1257L"),
        line("R-06", "E1", "2000.00", "400.00", tax_code="BR"),
    ]
    assert likely_causes(line("R-08", "E1", "2000.00", "400.00", tax_code="1257L"), baseline) == ()
    changed = line("R-08", "E1", "2000.00", "400.00", tax_code="1100L")
    assert likely_causes(changed, baseline) == (Cause.TAX_CODE_CHANGE,)


def test_new_starter_is_a_cause_even_with_no_baseline() -> None:
    current = line("R-08", "E9", "1500.00", "250.00", new_starter=True)
    assert likely_causes(current, []) == (Cause.NEW_STARTER,)


def test_causes_come_in_a_fixed_order() -> None:
    baseline = [line("R-07", "E1", "2000.00", "400.00")]
    current = line("R-08", "E1", "2000.00", "400.00", tax_code="BR", statutory="10.00")
    assert likely_causes(current, baseline) == (Cause.STATUTORY_PAYMENT, Cause.TAX_CODE_CHANGE)


def test_fewer_than_three_prior_runs_is_not_comparable_not_dropped() -> None:
    baseline = [line("R-07", "E2", "1500.00", "250.00"), line("R-06", "E2", "1500.00", "250.00")]
    result = employee_variance(
        line("R-08", "E2", "3000.00", "800.00"), baseline, DEFAULT_THRESHOLD_PERCENT
    )
    assert result.status is Status.NOT_COMPARABLE
    assert result.prior_runs == 2
    assert result.reason == "2 prior comparable run(s); 3 needed"
    assert not result.flagged
    gross = result.measure(Measure.GROSS)
    assert gross.current == Decimal("3000.00")
    assert gross.baseline is None and gross.amount is None and gross.percent is None


def test_an_employee_with_no_history_is_not_comparable() -> None:
    result = employee_variance(
        line("R-08", "E9", "1500.00", "250.00", new_starter=True), [], DEFAULT_THRESHOLD_PERCENT
    )
    assert result.status is Status.NOT_COMPARABLE
    assert result.prior_runs == 0
    assert result.causes == (Cause.NEW_STARTER,)


def test_three_prior_runs_is_comparable_and_flags_a_big_movement() -> None:
    baseline = [line(rid, "E1", "2000.00", "400.00") for rid in ("R-07", "R-06", "R-05")]
    result = employee_variance(
        line("R-08", "E1", "2600.00", "520.00"), baseline, DEFAULT_THRESHOLD_PERCENT
    )
    assert result.status is Status.COMPARABLE
    assert result.reason == ""
    assert result.flagged
    assert result.measure(Measure.GROSS).percent == Decimal("30.00")
    assert result.measure(Measure.NET).amount == Decimal("480.00")


def _report(
    current: PayRun,
    history: list[PayRun],
    threshold_percent: Decimal = DEFAULT_THRESHOLD_PERCENT,
) -> VarianceReport:
    return build_variance_report(
        current, history, stored_totals=stored(current), threshold_percent=threshold_percent
    )


def test_every_current_employee_appears_in_the_report() -> None:
    history = steady_history(("E1", "E2"))
    current = make_run(
        "R-08",
        [
            line("R-08", "E2", "2000.00", "400.00"),
            line("R-08", "E1", "2000.00", "400.00"),
            line("R-08", "E3", "1500.00", "250.00", new_starter=True),
        ],
    )
    report = _report(current, history)
    assert [e.employee_number for e in report.employees] == ["E1", "E2", "E3"]
    assert report.not_comparable_count == 1
    assert report.history_run_ids == ("R-07", "R-06", "R-05")


def test_current_totals_tie_to_the_stored_run_totals() -> None:
    current = make_run(
        "R-08",
        [
            line("R-08", "E1", "2600.00", "520.00"),
            line("R-08", "E3", "1500.00", "250.00", new_starter=True),
        ],
    )
    report = _report(current, steady_history())
    gross = report.total(Measure.GROSS)
    assert gross.current_total == Decimal("4100.00")
    assert gross.current_total == stored(current)["gross_earnings"]
    assert gross.comparable_current + gross.not_comparable_current == gross.current_total


def test_comparable_totals_carry_the_baseline_and_the_movement() -> None:
    current = make_run("R-08", [line("R-08", "E1", "2600.00", "520.00")])
    gross = _report(current, steady_history()).total(Measure.GROSS)
    assert gross.comparable_baseline == Decimal("2000.00")
    assert gross.variance == Decimal("600.00")


def test_report_refuses_totals_that_do_not_tie() -> None:
    current = make_run("R-08", [line("R-08", "E1", "2000.00", "400.00")])
    bad = {**stored(current), "gross_earnings": Decimal("2000.01")}
    with pytest.raises(VarianceTieOutError, match=CHECK_CODE) as error:
        build_variance_report(current, steady_history(), stored_totals=bad)
    assert "gross_earnings" in str(error.value)
    assert "total_deductions" not in str(error.value)


def test_report_refuses_stored_totals_with_a_missing_field() -> None:
    current = make_run("R-08", [line("R-08", "E1", "2000.00", "400.00")])
    with pytest.raises(VarianceError, match="no net_pay"):
        build_variance_report(
            current,
            steady_history(),
            stored_totals={"gross_earnings": "2000.00", "total_deductions": "400.00"},
        )


def test_threshold_is_configurable() -> None:
    current = make_run("R-08", [line("R-08", "E1", "2190.00", "438.00")])
    assert _report(current, steady_history()).flagged_count == 0
    strict = _report(current, steady_history(), threshold_percent=Decimal("5"))
    assert strict.flagged_count == 1
    assert strict.threshold_percent == Decimal("5")


def test_a_run_with_no_history_reports_everyone_as_not_comparable() -> None:
    current = make_run("R-08", [line("R-08", "E1", "2000.00", "400.00")])
    report = _report(current, [])
    assert report.not_comparable_count == 1
    assert report.total(Measure.NET).comparable_current == Decimal("0.00")
    assert report.total(Measure.NET).current_total == Decimal("1600.00")


def _export_fixture() -> tuple[PayRun, list[PayRun]]:
    current = make_run(
        "R-08",
        [
            line("R-08", "E1", "2600.00", "520.00"),
            line("R-08", "E3", "1500.00", "250.00", new_starter=True),
        ],
    )
    return current, steady_history()


def test_export_is_utf8_with_a_byte_order_mark() -> None:
    current, history = _export_fixture()
    data = export_csv(_report(current, history))
    assert data.startswith(b"\xef\xbb\xbf")
    data.decode("utf-8")


def test_export_header_and_row_order() -> None:
    current, history = _export_fixture()
    text = export_csv(_report(current, history)).decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(text)))
    assert tuple(rows[0]) == EXPORT_COLUMNS
    assert [r[0] for r in rows[1:]] == ["employee", "employee", "comparable_total", "total"]
    assert [r[2] for r in rows[1:3]] == ["E1", "E3"]


def test_export_quotes_every_field_and_ends_lines_with_lf() -> None:
    current, history = _export_fixture()
    text = export_csv(_report(current, history)).decode("utf-8-sig")
    assert "\r" not in text
    assert all(line.startswith('"') and line.endswith('"') for line in text.splitlines())


def test_not_comparable_employee_has_empty_baseline_cells() -> None:
    current, history = _export_fixture()
    rows = {r["employee_number"]: r for r in export_rows(_report(current, history))}
    starter = rows["E3"]
    assert starter["status"] == "not_comparable"
    assert starter["causes"] == "new_starter"
    assert starter["gross_current"] == "1500.00"
    assert starter["gross_baseline"] == "" and starter["gross_variance_pct"] == ""


def test_export_total_row_equals_the_stored_totals() -> None:
    current, history = _export_fixture()
    total = export_rows(_report(current, history))[-1]
    assert total["row_type"] == "total"
    assert total["gross_current"] == f"{stored(current)['gross_earnings']:.2f}"
    assert total["net_current"] == f"{stored(current)['net_pay']:.2f}"
    assert total["gross_baseline"] == ""


def test_export_money_is_two_places_without_separators() -> None:
    current = make_run("R-08", [line("R-08", "E1", "12345.5", "1000")])
    row = export_rows(_report(current, []))[0]
    assert row["gross_current"] == "12345.50"
    assert row["deductions_current"] == "1000.00"


def test_flag_threshold_is_inclusive() -> None:
    """A movement of exactly the threshold is flagged: the ticket says "reaches"."""
    assert is_flagged(Decimal("200.00"), Decimal("10.00"), Decimal("10.00"))
    assert not is_flagged(Decimal("199.98"), Decimal("9.99"), Decimal("10.00"))


ROOT = Path(__file__).resolve().parents[2]
COLUMNS_FILE = ROOT / "docs" / "handbook" / "payroll-variance-columns.csv"
EXAMPLE_FILE = ROOT / "docs" / "handbook" / "payroll-variance-example.csv"


def example_report() -> VarianceReport:
    """Five employees on monthly run R-08: steady, statutory pay, tax code, two not comparable."""
    history_spec = {
        "R-05": {
            "E001": ("2490.00", "448.00"),
            "E002": ("2200.00", "380.00"),
            "E003": ("1800.00", "320.00"),
        },
        "R-06": {
            "E001": ("2500.00", "450.00"),
            "E002": ("2200.00", "380.00"),
            "E003": ("1800.00", "320.00"),
            "E005": ("1600.00", "270.00"),
        },
        "R-07": {
            "E001": ("2510.00", "452.00"),
            "E002": ("2200.00", "380.00"),
            "E003": ("1800.00", "320.00"),
            "E005": ("1600.00", "270.00"),
        },
    }
    history = [
        make_run(rid, [line(rid, e, g, d) for e, (g, d) in rows.items()])
        for rid, rows in history_spec.items()
    ]
    current = make_run(
        "R-08",
        [
            line("R-08", "E001", "2500.00", "450.00"),
            line("R-08", "E002", "3050.00", "560.00", statutory="850.00"),
            line("R-08", "E003", "1800.00", "410.00", tax_code="BR"),
            line("R-08", "E004", "1950.00", "340.00", new_starter=True),
            line("R-08", "E005", "1600.00", "270.00"),
        ],
    )
    return build_variance_report(current, history, stored_totals=stored(current))


def test_columns_file_matches_the_export_columns() -> None:
    with COLUMNS_FILE.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert [r["column"] for r in rows] == list(EXPORT_COLUMNS)
    assert [int(r["position"]) for r in rows] == list(range(1, len(EXPORT_COLUMNS) + 1))


def test_worked_example_is_what_the_report_produces() -> None:
    text = EXAMPLE_FILE.read_bytes().decode("utf-8-sig")
    expected = "\n".join(text.splitlines()) + "\n"
    assert export_csv(example_report()).decode("utf-8-sig") == expected


def test_worked_example_shows_each_kind_of_row() -> None:
    by_employee = {e.employee_number: e for e in example_report().employees}
    assert not by_employee["E001"].flagged
    assert by_employee["E002"].flagged
    assert by_employee["E002"].causes == (Cause.STATUTORY_PAYMENT,)
    assert by_employee["E003"].causes == (Cause.TAX_CODE_CHANGE,)
    assert by_employee["E004"].status is Status.NOT_COMPARABLE
    assert by_employee["E005"].reason == "2 prior comparable run(s); 3 needed"
