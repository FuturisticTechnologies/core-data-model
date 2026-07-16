"""SSP and SMP eligibility audit by employee (SNOV-460).

Checks the earnings test against the lower earnings limit in force for the period, the
result before and after the 2026/27 reference data load, the reason given for every
change, and what the real reference data produces.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from app.core.reference_change_log import ReferenceRow, load_rows
from app.core.statutory_eligibility_audit import (
    AUDIT_COLUMNS,
    SCHEMES,
    AuditError,
    Reason,
    Result,
    StatutoryPayment,
    audit_csv,
    audit_eligibility,
    audit_rows,
    evaluate_after_load,
    evaluate_before_load,
    lel_carried_forward,
    lel_in_force,
    rows_before_load,
)
from app.core.statutory_reference import SEED_ROWS

D = Decimal
HANDBOOK = Path(__file__).resolve().parents[2] / "docs" / "handbook"


def real_rows() -> list[ReferenceRow]:
    return load_rows("statutory", SEED_ROWS)


def lel_2026(value: str = "129") -> list[ReferenceRow]:
    return load_rows("statutory", [{
        "code": "LEL_WEEKLY", "value": value, "valid_from": "2026-04-06",
        "valid_to": "2027-04-05", "tax_year": "2026/27", "source_url": "https://www.gov.uk/example",
    }])


def pay(pid: str, employee: str, scheme: str, day: date, awe: str) -> StatutoryPayment:
    return StatutoryPayment(pid, employee, scheme, day, D(awe))


def test_a_payment_names_its_scheme_in_upper_case() -> None:
    assert pay("P", "E", "smp", date(2026, 6, 1), "200").scheme == "SMP"
    assert SCHEMES == ("SSP", "SMP", "SPP")


def test_a_payment_must_have_ids_a_known_scheme_and_money_earnings() -> None:
    with pytest.raises(AuditError, match="scheme must be one of"):
        pay("P", "E", "SAP", date(2026, 6, 1), "200")
    with pytest.raises(AuditError, match="payment_id"):
        pay(" ", "E", "SSP", date(2026, 6, 1), "200")
    with pytest.raises(AuditError, match="employee_id"):
        pay("P", "", "SSP", date(2026, 6, 1), "200")
    with pytest.raises(AuditError, match="float"):
        StatutoryPayment("P", "E", "SSP", date(2026, 6, 1), 200.5)  # type: ignore[arg-type]
    assert pay("P", "E", "SSP", date(2026, 6, 1), "200.005").average_weekly_earnings == D("200.01")


def test_the_lel_in_force_is_the_row_whose_period_covers_the_date() -> None:
    assert lel_in_force(real_rows(), date(2026, 3, 10)) == D("125")
    assert lel_in_force(real_rows(), date(2025, 4, 6)) == D("125")


def test_the_last_day_of_the_period_is_covered_and_the_next_day_is_not() -> None:
    assert lel_in_force(real_rows(), date(2026, 4, 5)) == D("125")
    assert lel_in_force(real_rows(), date(2026, 4, 6)) is None


def test_no_row_for_the_date_gives_none_not_a_default() -> None:
    assert lel_in_force(real_rows(), date(2026, 5, 12)) is None
    assert lel_in_force(real_rows(), date(2025, 1, 1)) is None


def test_two_rows_covering_one_day_stop_the_audit() -> None:
    clash = [*real_rows(), *load_rows("statutory", [{
        "code": "LEL_WEEKLY", "value": "130", "valid_from": "2026-01-01", "valid_to": "2026-12-31",
        "tax_year": "2025/26", "source_url": "x",
    }])]
    with pytest.raises(AuditError, match="2 LEL_WEEKLY rows cover 2026-03-10"):
        lel_in_force(clash, date(2026, 3, 10))


def test_the_last_lel_is_carried_forward_past_the_end_of_its_period() -> None:
    assert lel_carried_forward(real_rows(), date(2026, 5, 12)) == D("125")
    assert lel_carried_forward(real_rows(), date(2025, 1, 1)) is None
    assert lel_carried_forward([*real_rows(), *lel_2026()], date(2026, 5, 12)) == D("129")


def test_only_the_rows_from_before_the_load_are_kept() -> None:
    earlier = rows_before_load([*real_rows(), *lel_2026()], "2026/27")
    assert {r.tax_year for r in earlier} == {"2025/26"}


def test_smp_and_spp_are_eligible_at_or_above_the_lel_and_not_below_it() -> None:
    rows = real_rows()
    at = evaluate_after_load(pay("P", "E", "SMP", date(2026, 3, 10), "125"), rows)
    below = evaluate_after_load(pay("P", "E", "SPP", date(2026, 3, 10), "124.99"), rows)
    assert (at.result, at.reason, at.lel) == (Result.ELIGIBLE, Reason.AT_OR_ABOVE_LEL, D("125"))
    assert (below.result, below.reason) == (Result.NOT_ELIGIBLE, Reason.BELOW_LEL)


def test_ssp_has_the_same_earnings_test_up_to_5_april_2026() -> None:
    low = evaluate_after_load(pay("P", "E", "SSP", date(2026, 4, 5), "110"), real_rows())
    high = evaluate_after_load(pay("P", "E", "SSP", date(2026, 4, 5), "130"), real_rows())
    assert (low.result, high.result) == (Result.NOT_ELIGIBLE, Result.ELIGIBLE)


def test_ssp_has_no_earnings_test_from_6_april_2026() -> None:
    result = evaluate_after_load(pay("P", "E", "SSP", date(2026, 4, 6), "10"), real_rows())
    assert (result.result, result.reason) == (Result.ELIGIBLE, Reason.NO_EARNINGS_TEST)
    assert result.lel is None


def test_smp_in_a_period_with_no_lel_is_not_testable_rather_than_guessed() -> None:
    result = evaluate_after_load(pay("P", "E", "SMP", date(2026, 6, 1), "10000"), real_rows())
    assert (result.result, result.reason) == (Result.NOT_TESTABLE, Reason.NO_LEL_IN_FORCE)
    assert result.lel is None


def test_before_the_load_the_last_lel_was_used_and_ssp_had_its_test() -> None:
    earlier = rows_before_load(real_rows(), "2026/27")
    smp = evaluate_before_load(pay("P", "E", "SMP", date(2026, 6, 1), "200"), earlier)
    ssp = evaluate_before_load(pay("P", "E", "SSP", date(2026, 6, 1), "110"), earlier)
    assert (smp.result, smp.lel) == (Result.ELIGIBLE, D("125"))
    assert (ssp.result, ssp.lel) == (Result.NOT_ELIGIBLE, D("125"))


def test_before_any_lel_exists_the_result_is_not_testable() -> None:
    early = evaluate_before_load(pay("P", "E", "SMP", date(2024, 1, 1), "200"), real_rows())
    assert early.result == Result.NOT_TESTABLE


def payments() -> list[StatutoryPayment]:
    return [
        pay("P1", "E1", "SSP", date(2026, 3, 10), "120"),
        pay("P2", "E2", "SSP", date(2026, 5, 12), "110"),
        pay("P3", "E3", "SSP", date(2026, 5, 12), "300"),
        pay("P4", "E4", "SMP", date(2026, 2, 2), "200"),
        pay("P5", "E5", "SMP", date(2026, 6, 1), "200"),
        pay("P6", "E6", "SPP", date(2026, 7, 1), "100"),
        pay("P7", "E7", "SMP", date(2026, 3, 30), "120"),
    ]


def real_audit():
    return audit_eligibility(payments(), real_rows())


def test_only_the_results_that_changed_are_listed_as_changes() -> None:
    assert [a.payment.employee_id for a in real_audit().changes] == ["E2", "E5", "E6"]
    assert len(real_audit().audited) == 7


def test_a_result_that_did_not_change_has_no_reason() -> None:
    for audited in real_audit().audited:
        assert (audited.reason is None) == (not audited.changed)


def test_the_ssp_change_is_the_removal_of_the_earnings_test() -> None:
    e2 = next(a for a in real_audit().audited if a.payment.employee_id == "E2")
    assert (e2.before.result, e2.after.result) == (Result.NOT_ELIGIBLE, Result.ELIGIBLE)
    assert e2.reason == Reason.SSP_TEST_REMOVED


def test_the_smp_and_spp_changes_are_the_lel_not_being_loaded_for_2026_27() -> None:
    changes = {a.payment.employee_id: a for a in real_audit().changes}
    assert changes["E5"].reason == changes["E6"].reason == Reason.LEL_NOT_LOADED
    assert changes["E5"].before.result == Result.ELIGIBLE
    assert changes["E6"].before.result == Result.NOT_ELIGIBLE
    assert changes["E5"].after.result == Result.NOT_TESTABLE


def test_a_raised_lel_changes_the_result_and_the_reason_is_the_lel() -> None:
    audit = audit_eligibility(
        [pay("P8", "E8", "SMP", date(2026, 5, 1), "127")], [*real_rows(), *lel_2026("129")]
    )
    (change,) = audit.changes
    assert (change.before.lel, change.after.lel) == (D("125"), D("129"))
    assert (change.before.result, change.after.result) == (Result.ELIGIBLE, Result.NOT_ELIGIBLE)
    assert change.reason == Reason.LEL_CHANGED


def test_counts_by_result_before_and_after() -> None:
    audit = real_audit()
    assert audit.count(Result.NOT_TESTABLE) == 2
    assert audit.count(Result.NOT_TESTABLE, after=False) == 0
    assert audit.count(Result.ELIGIBLE, after=False) == 3


def test_a_payment_listed_twice_is_refused() -> None:
    with pytest.raises(AuditError, match="more than once"):
        audit_eligibility([*payments(), payments()[0]], real_rows())


def test_rows_are_ordered_by_employee_and_say_whether_the_result_changed() -> None:
    rows = audit_rows(real_audit())
    assert [r["employee_id"] for r in rows] == ["E1", "E2", "E3", "E4", "E5", "E6", "E7"]
    assert tuple(rows[0]) == AUDIT_COLUMNS
    e2 = rows[1]
    outcome = (e2["result_before"], e2["result_after"], e2["changed"])
    assert outcome == ("not_eligible", "eligible", "yes")
    assert e2["reason"] == "ssp_earnings_test_removed" and e2["lel_after"] == ""
    assert rows[0]["changed"] == "no" and rows[0]["reason"] == ""


def test_the_changes_only_export_has_just_the_changes() -> None:
    rows = audit_rows(real_audit(), changes_only=True)
    assert [r["employee_id"] for r in rows] == ["E2", "E5", "E6"]


def test_the_file_is_utf8_with_a_bom_and_every_field_quoted() -> None:
    data = audit_csv(real_audit())
    assert data.startswith(b"\xef\xbb\xbf")
    assert data.decode("utf-8-sig").splitlines()[0] == ",".join(f'"{c}"' for c in AUDIT_COLUMNS)


def example_bytes() -> bytes:
    return audit_csv(real_audit())


def test_worked_example_is_what_the_audit_produces() -> None:
    assert (HANDBOOK / "statutory-eligibility-audit-example.csv").read_bytes() == example_bytes()


def test_the_2026_27_lel_is_not_in_the_reference_data_so_smp_and_spp_are_not_testable() -> None:
    assert lel_in_force(real_rows(), date(2026, 6, 1)) is None, (
        "the 2026/27 LEL has been seeded: update the audit page and example"
    )
