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
    DETAIL_COLUMNS,
    SUMMARY_COLUMNS,
    AnomalyError,
    AnomalyTieOutError,
    EmployeeFacts,
    NetPayLine,
    Reason,
    RunNet,
    Threshold,
    build_reports,
    build_run_report,
    classify,
    detail_csv,
    detail_rows,
    is_flagged,
    movements_between,
    summary_csv,
    summary_rows,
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


def test_movements_cover_everyone_in_either_run() -> None:
    moves = {m.employee_id: m for m in movements_between(previous_run(), current_run())}
    assert set(moves) == {"E1", "E2", "E3", "E4", "E5", "E6", "E7"}
    assert moves["E2"].amount == D("400.00") and moves["E2"].percent == D("20.00")
    assert moves["E4"].percent == D("-25.00") and moves["E6"].percent == D("-50.00")


def test_someone_missing_from_a_run_has_nothing_in_it() -> None:
    moves = {m.employee_id: m for m in movements_between(previous_run(), current_run())}
    assert (moves["E5"].in_previous, moves["E5"].in_current) == (True, False)
    assert moves["E5"].current_net == D("0") and moves["E5"].percent == D("-100.00")
    assert (moves["E7"].in_previous, moves["E7"].in_current) == (False, True)
    assert moves["E7"].previous_net == D("0") and moves["E7"].percent is None


def test_a_move_of_exactly_the_threshold_is_not_flagged() -> None:
    moves = movements_between(
        run("P", date(2026, 5, 6), date(2026, 6, 5), E="2000.00"),
        run("C", date(2026, 6, 6), date(2026, 7, 5), E="2200.00"),
    )
    assert moves[0].percent == D("10.00") and not is_flagged(moves[0], Threshold())
    assert is_flagged(moves[0], Threshold(percent=D("9.99")))


def test_the_minimum_amount_must_also_be_exceeded() -> None:
    (move,) = [m for m in movements_between(previous_run(), current_run()) if m.employee_id == "E2"]
    assert is_flagged(move, Threshold())
    assert is_flagged(move, Threshold(minimum_amount=D("399.99")))
    assert not is_flagged(move, Threshold(minimum_amount=D("400.00")))


def test_a_new_starter_has_no_percentage_so_only_the_minimum_applies() -> None:
    (move,) = [m for m in movements_between(previous_run(), current_run()) if m.employee_id == "E7"]
    assert is_flagged(move, Threshold(percent=D("99999")))
    assert not is_flagged(move, Threshold(minimum_amount=D("1800")))


def test_a_stable_employee_is_never_flagged() -> None:
    (move,) = [m for m in movements_between(previous_run(), current_run()) if m.employee_id == "E1"]
    assert not is_flagged(move, Threshold(percent=D("0")))


def reason_for(employee: str, facts_list: list[EmployeeFacts] | None = None) -> Reason:
    prev, cur = previous_run(), current_run()
    move = next(m for m in movements_between(prev, cur) if m.employee_id == employee)
    known = {f.employee_id: f for f in (facts_list if facts_list is not None else facts())}
    return classify(move, known.get(employee), prev, cur)


def test_each_reason_is_found_from_the_facts() -> None:
    assert reason_for("E7") == Reason.NEW_STARTER
    assert reason_for("E5") == Reason.LEAVER
    assert reason_for("E2") == Reason.RATE_CHANGE


def test_a_movement_with_no_known_cause_is_unexplained() -> None:
    assert reason_for("E4") == Reason.UNEXPLAINED
    assert reason_for("E6") == Reason.UNEXPLAINED


def test_a_start_date_before_the_period_does_not_explain_a_new_starter() -> None:
    late = [EmployeeFacts("E7", start_date=date(2026, 5, 20))]
    assert reason_for("E7", late) == Reason.UNEXPLAINED


def test_a_leaving_date_before_the_period_does_not_explain_a_leaver() -> None:
    gone = [EmployeeFacts("E5", leaving_date=date(2026, 5, 31))]
    assert reason_for("E5", gone) == Reason.UNEXPLAINED


def test_a_rate_change_needs_the_employee_in_both_runs() -> None:
    assert reason_for("E7", [EmployeeFacts("E7", rate_change_date=date(2026, 6, 10))]) == (
        Reason.UNEXPLAINED
    )


def test_the_period_boundaries_are_after_the_last_run_and_up_to_this_one() -> None:
    on_last_day = [EmployeeFacts("E2", rate_change_date=date(2026, 7, 5))]
    on_previous_end = [EmployeeFacts("E2", rate_change_date=date(2026, 6, 5))]
    assert reason_for("E2", on_last_day) == Reason.RATE_CHANGE
    assert reason_for("E2", on_previous_end) == Reason.UNEXPLAINED


def test_a_leaver_who_also_had_a_rate_change_is_a_leaver() -> None:
    both = [EmployeeFacts("E5", leaving_date=date(2026, 6, 20), rate_change_date=date(2026, 6, 7))]
    assert reason_for("E5", both) == Reason.LEAVER


def report():
    return build_run_report(previous_run(), current_run(), facts())


def test_the_report_flags_the_right_employees_with_their_reasons() -> None:
    assert {f.movement.employee_id: f.reason for f in report().flagged} == {
        "E2": Reason.RATE_CHANGE, "E4": Reason.UNEXPLAINED, "E5": Reason.LEAVER,
        "E6": Reason.UNEXPLAINED, "E7": Reason.NEW_STARTER,
    }
    assert report().employees_compared == 7


def test_the_report_gives_the_employee_count_and_value_by_reason() -> None:
    totals = {
        t.reason: (t.employees, t.total_movement, t.total_absolute) for t in report().by_reason
    }
    assert totals == {
        Reason.NEW_STARTER: (1, D("1800.00"), D("1800.00")),
        Reason.LEAVER: (1, D("-2000.00"), D("2000.00")),
        Reason.RATE_CHANGE: (1, D("400.00"), D("400.00")),
        Reason.UNEXPLAINED: (2, D("-1500.00"), D("1500.00")),
    }


def test_the_run_totals_are_the_flagged_count_and_value() -> None:
    r = report()
    assert r.flagged_employees == 5
    assert r.flagged_value == D("-1300.00") and r.flagged_absolute == D("5700.00")


def test_flagged_and_unflagged_movements_add_up_to_the_change_in_net_pay() -> None:
    r = report()
    assert r.total_movement == current_run().total - previous_run().total == D("-1200.00")
    assert r.total_movement - r.flagged_value == D("100.00")


def test_every_reason_is_present_even_when_nothing_was_flagged() -> None:
    quiet = build_run_report(previous_run(), previous_run())
    assert [t.employees for t in quiet.by_reason] == [0, 0, 0, 0]
    assert quiet.flagged_employees == 0 and quiet.flagged_value == D("0")


def test_a_looser_threshold_flags_fewer() -> None:
    loose = build_run_report(previous_run(), current_run(), facts(), Threshold(percent=D("30")))
    assert {f.movement.employee_id for f in loose.flagged} == {"E5", "E6", "E7"}


def test_a_report_that_does_not_tie_out_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    real = net_pay_anomaly.movements_between
    monkeypatch.setattr(
        net_pay_anomaly,
        "movements_between",
        lambda a, b: [m for m in real(a, b) if m.employee_id != "E2"],
    )
    with pytest.raises(AnomalyTieOutError, match="PR-ANOM-01"):
        build_run_report(previous_run(), current_run(), facts())


def three_runs() -> list[RunNet]:
    third = run(
        "R-07", date(2026, 7, 6), date(2026, 8, 5), E1="2000.00", E2="2400.00", E7="1800.00"
    )
    return [third, current_run(), previous_run()]


def test_each_run_after_the_first_is_compared_with_the_one_before_it() -> None:
    reports = build_reports(three_runs(), facts())
    assert [(r.run_id, r.previous_run_id) for r in reports] == [("R-06", "R-05"), ("R-07", "R-06")]


def test_a_single_run_has_nothing_to_compare_with() -> None:
    assert build_reports([previous_run()]) == []


def test_runs_with_overlapping_periods_are_refused() -> None:
    clash = run("R-X", date(2026, 6, 1), date(2026, 6, 30), E1="1")
    with pytest.raises(AnomalyError, match="overlapping periods"):
        build_reports([previous_run(), clash])


def test_detail_rows_list_flagged_employees_biggest_movement_first() -> None:
    rows = detail_rows(build_reports([previous_run(), current_run()], facts()))
    assert [r["employee_id"] for r in rows] == ["E5", "E7", "E6", "E4", "E2"]
    assert tuple(rows[0]) == DETAIL_COLUMNS
    assert rows[0]["movement"] == "-2000.00" and rows[0]["movement_percent"] == "-100.00"
    assert rows[1]["movement_percent"] == ""


def test_summary_rows_have_every_reason_then_an_all_row() -> None:
    rows = summary_rows(build_reports([previous_run(), current_run()], facts()))
    assert [r["reason"] for r in rows] == [
        "new_starter", "leaver", "rate_change", "unexplained", "all"
    ]
    assert tuple(rows[0]) == SUMMARY_COLUMNS
    assert (rows[-1]["employees"], rows[-1]["total_movement"]) == ("5", "-1300.00")


def test_files_are_utf8_with_a_bom_and_every_field_quoted() -> None:
    reports = build_reports([previous_run(), current_run()], facts())
    files = ((detail_csv(reports), DETAIL_COLUMNS), (summary_csv(reports), SUMMARY_COLUMNS))
    for data, columns in files:
        assert data.startswith(b"\xef\xbb\xbf")
        assert data.decode("utf-8-sig").splitlines()[0] == ",".join(f'"{c}"' for c in columns)


def example_bytes() -> bytes:
    return detail_csv(build_reports([previous_run(), current_run()], facts()))


def summary_bytes() -> bytes:
    return summary_csv(build_reports([previous_run(), current_run()], facts()))


def test_worked_examples_are_what_the_report_produces() -> None:
    assert (HANDBOOK / "net-pay-anomaly-example.csv").read_bytes() == example_bytes()
    assert (HANDBOOK / "net-pay-anomaly-summary-example.csv").read_bytes() == summary_bytes()
