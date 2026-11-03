"""Payroll evidence export for reconciliation and audit (SNOV-449).

Tests for ``app.core.payroll_evidence_export``: the grain and control-row rules it
inherits from the pay run reconciliation export, the evidence columns and their
sources, the all-or-nothing statutory and pension columns, the refusal to emit a
file when the control row's totals disagree, tenant scoping, who and when, and the
replacement of an earlier export for the same period.
"""
from __future__ import annotations

import csv
import hashlib
import io
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from app.core.payroll_evidence_export import (
    CHECK_TIE_BACK,
    EvidenceError,
    EvidenceLine,
    EvidenceTieBackError,
    RunEvidence,
    RunHeader,
    TenantScopeError,
    control_for,
    tie_back,
)

TENANT = "T-1"
OTHER_TENANT = "T-2"
PERIOD = (date(2026, 7, 6), date(2026, 8, 5))
LEDGER_HASH = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
D = Decimal
PRODUCED_AT = datetime(2026, 8, 7, 9, 30, 15, 123456, tzinfo=UTC)


def line(
    run: str,
    number: str,
    gross: str,
    deductions: str,
    *,
    employer_ni: str = "0.00",
    tax_code: str = "1257L",
    category: str = "A",
    statutory: str | None = None,
    employee_pension: str | None = None,
    employer_pension: str | None = None,
) -> EvidenceLine:
    return EvidenceLine(
        pay_run_id=run,
        employee_number=number,
        employee_name=f"Example Employee {number}",
        gross_pay=D(gross),
        total_deductions=D(deductions),
        net_pay=D(gross) - D(deductions),
        employer_ni=D(employer_ni),
        tax_code=tax_code,
        tax_code_source="P45",
        ni_category=category,
        ni_category_source="EMPLOYEE_RECORD",
        ni_primary_threshold=D("1048.00"),
        ni_secondary_threshold=D("417.00"),
        ni_upper_earnings_limit=D("4189.00"),
        ni_thresholds_source="NI_2026_27",
        statutory_pay=D(statutory) if statutory is not None else None,
        employee_pension=D(employee_pension) if employee_pension is not None else None,
        employer_pension=D(employer_pension) if employer_pension is not None else None,
    )


def header(
    run: str = "R-1",
    *,
    tenant: str = TENANT,
    gross: str = "0.00",
    deductions: str = "0.00",
    net: str = "0.00",
    employer_ni: str = "0.00",
    count: int = 0,
    period: tuple[date, date] = PERIOD,
) -> RunHeader:
    return RunHeader(
        tenant_id=tenant,
        pay_run_id=run,
        period_start=period[0],
        period_end=period[1],
        payment_date=date(2026, 7, 31),
        calculation_version="m5-basic-v1",
        ledger_entry_hash=LEDGER_HASH,
        stored_gross_pay=D(gross),
        stored_total_deductions=D(deductions),
        stored_net_pay=D(net),
        stored_employer_ni=D(employer_ni),
        stored_employee_count=count,
    )


def make_run(
    run: str,
    lines: list[EvidenceLine],
    *,
    tenant: str = TENANT,
    period: tuple[date, date] = PERIOD,
) -> RunEvidence:
    """A run whose stored totals are exactly the sums of its lines."""
    gross = sum((x.gross_pay for x in lines), D("0.00"))
    deductions = sum((x.total_deductions for x in lines), D("0.00"))
    net = sum((x.net_pay for x in lines), D("0.00"))
    employer_ni = sum((x.employer_ni for x in lines), D("0.00"))
    head = header(
        run,
        tenant=tenant,
        gross=str(gross),
        deductions=str(deductions),
        net=str(net),
        employer_ni=str(employer_ni),
        count=len(lines),
        period=period,
    )
    return RunEvidence(head, tuple(lines))


def two_employees(run: str = "R-1") -> list[EvidenceLine]:
    return [
        line(run, "EMP-002", "1800.00", "320.50", employer_ni="215.40"),
        line(run, "EMP-001", "2500.00", "450.00", employer_ni="300.00"),
    ]


def test_net_pay_must_equal_gross_less_deductions() -> None:
    with pytest.raises(EvidenceError, match="is not net"):
        EvidenceLine(
            "R-1", "E1", "Name", D("100"), D("10"), D("80"), D("0"), "1257L", "P45", "A",
            "EMPLOYEE_RECORD", D("1048"), D("417"), D("4189"), "NI_2026_27",
        )


def test_tax_code_is_normalised_and_checked() -> None:
    assert line("R-1", "E1", "100.00", "10.00", tax_code=" 1257l ").tax_code == "1257L"
    with pytest.raises(EvidenceError, match="not a valid tax code"):
        line("R-1", "E1", "100.00", "10.00", tax_code="WRONG")


def test_tax_code_source_must_be_a_known_source() -> None:
    kwargs = {
        "pay_run_id": "R-1", "employee_number": "E1", "employee_name": "N", "gross_pay": D("1"),
        "total_deductions": D("0"), "net_pay": D("1"), "employer_ni": D("0"), "tax_code": "BR",
        "ni_category": "A", "ni_category_source": "EMPLOYEE_RECORD", "ni_primary_threshold": D("1"),
        "ni_secondary_threshold": D("1"), "ni_upper_earnings_limit": D("1"),
        "ni_thresholds_source": "X",
    }
    with pytest.raises(EvidenceError, match="tax code source must be one of"):
        EvidenceLine(tax_code_source="GUESS", **kwargs)  # type: ignore[arg-type]
    assert EvidenceLine(tax_code_source="P6_P9_NOTICE", **kwargs).tax_code_source == "P6_P9_NOTICE"  # type: ignore[arg-type]


def test_ni_category_must_be_a_real_category() -> None:
    assert line("R-1", "E1", "100.00", "10.00", category="b").ni_category == "B"
    with pytest.raises(EvidenceError, match="not an NI category"):
        line("R-1", "E1", "100.00", "10.00", category="Q")


def test_thresholds_must_be_positive_and_every_source_present() -> None:
    kwargs = {
        "pay_run_id": "R-1", "employee_number": "E1", "employee_name": "N", "gross_pay": D("1"),
        "total_deductions": D("0"), "net_pay": D("1"), "employer_ni": D("0"), "tax_code": "BR",
        "tax_code_source": "P45", "ni_category": "A", "ni_primary_threshold": D("1"),
        "ni_secondary_threshold": D("1"), "ni_upper_earnings_limit": D("1"),
    }
    with pytest.raises(EvidenceError, match="ni_thresholds_source must be a non-empty"):
        EvidenceLine(ni_category_source="X", ni_thresholds_source=" ", **kwargs)  # type: ignore[arg-type]
    with pytest.raises(EvidenceError, match="ni_category_source must be a non-empty"):
        EvidenceLine(ni_category_source="", ni_thresholds_source="X", **kwargs)  # type: ignore[arg-type]
    bad = {**kwargs, "ni_primary_threshold": D("0")}
    with pytest.raises(EvidenceError, match="must be positive"):
        EvidenceLine(ni_category_source="X", ni_thresholds_source="X", **bad)  # type: ignore[arg-type]


def test_floats_and_missing_figures_are_refused() -> None:
    with pytest.raises(EvidenceError, match="float"):
        RunHeader(
            TENANT, "R-1", *PERIOD, date(2026, 7, 31), "v1", LEDGER_HASH,
            1.5, D("0"), D("0"), D("0"), 0,  # type: ignore[arg-type]
        )
    with pytest.raises(EvidenceError, match="is missing"):
        RunHeader(
            TENANT, "R-1", *PERIOD, date(2026, 7, 31), "v1", LEDGER_HASH,
            None, D("0"), D("0"), D("0"), 0,  # type: ignore[arg-type]
        )


def test_header_needs_a_valid_ledger_hash_and_period() -> None:
    with pytest.raises(EvidenceError, match="64 hex digits"):
        RunHeader(
            TENANT, "R-1", *PERIOD, date(2026, 7, 31), "v1", "abc",
            D("0"), D("0"), D("0"), D("0"), 0,
        )
    with pytest.raises(EvidenceError, match="ends before it starts"):
        header(period=(date(2026, 8, 5), date(2026, 7, 6)))


def test_run_orders_employees_and_keeps_one_row_each() -> None:
    run = make_run("R-1", two_employees())
    assert [x.employee_number for x in run.lines] == ["EMP-001", "EMP-002"]


def test_run_refuses_a_line_from_another_run() -> None:
    with pytest.raises(EvidenceError, match="belongs to run R-9"):
        make_run("R-1", [line("R-9", "E1", "100.00", "10.00")])


def test_run_refuses_an_employee_twice() -> None:
    with pytest.raises(EvidenceError, match="appears twice"):
        make_run("R-1", [line("R-1", "E1", "100.00", "10.00"), line("R-1", "E1", "5.00", "0")])


def test_run_refuses_mixed_currencies() -> None:
    usd = EvidenceLine(
        "R-1", "E2", "N", D("10"), D("0"), D("10"), D("0"), "BR", "P45", "A", "EMPLOYEE_RECORD",
        D("1048"), D("417"), D("4189"), "NI_2026_27", currency="USD",
    )
    with pytest.raises(EvidenceError, match="mixes currencies"):
        make_run("R-1", [line("R-1", "E1", "100.00", "10.00"), usd])


def test_statutory_and_pension_columns_are_all_or_nothing() -> None:
    mixed = [
        line("R-1", "E1", "100.00", "10.00", statutory="50.00"),
        line("R-1", "E2", "100.00", "10.00"),
    ]
    with pytest.raises(EvidenceError, match="statutory_pay is given for some employees"):
        make_run("R-1", mixed)


def test_optional_columns_are_available_only_when_every_line_has_them() -> None:
    none = make_run("R-1", two_employees())
    assert not none.has("statutory_pay")
    full = make_run(
        "R-1",
        [
            line(
                "R-1", "E1", "100.00", "10.00",
                statutory="0.00", employee_pension="5.00", employer_pension="7.50",
            ),
            line(
                "R-1", "E2", "100.00", "10.00",
                statutory="0.00", employee_pension="5.00", employer_pension="7.50",
            ),
        ],
    )
    assert full.has("statutory_pay") and full.has("employee_pension")


def test_control_sums_the_employee_rows() -> None:
    control = control_for(make_run("R-1", two_employees()))
    assert control.gross_pay == D("4300.00")
    assert control.total_deductions == D("770.50")
    assert control.net_pay == D("3529.50")
    assert control.employer_ni == D("515.40")
    assert control.employee_count == 2


def test_control_leaves_unavailable_columns_empty_not_zero() -> None:
    control = control_for(make_run("R-1", two_employees()))
    assert control.statutory_pay is None
    assert control.employee_pension is None and control.employer_pension is None


def test_control_sums_optional_columns_when_available() -> None:
    lines = [
        line(
            "R-1", "E1", "100.00", "10.00",
            statutory="40.00", employee_pension="5.00", employer_pension="7.50",
        ),
        line(
            "R-1", "E2", "200.00", "20.00",
            statutory="0.00", employee_pension="10.00", employer_pension="15.00",
        ),
    ]
    control = control_for(make_run("R-1", lines))
    assert control.statutory_pay == D("40.00")
    assert control.employee_pension == D("15.00")
    assert control.employer_pension == D("22.50")


def test_a_run_that_ties_back_returns_its_control() -> None:
    assert tie_back(make_run("R-1", two_employees())).employee_count == 2


def test_a_run_with_no_employees_ties_back_only_to_zero_totals() -> None:
    assert tie_back(make_run("R-1", [])).employee_count == 0
    with pytest.raises(EvidenceTieBackError):
        tie_back(RunEvidence(header(gross="1.00", net="1.00", count=0), ()))


@pytest.mark.parametrize(
    ("override", "column", "stored_column"),
    [
        ({"gross": "4300.01"}, "gross_pay", "stored_gross_pay"),
        ({"deductions": "770.49"}, "total_deductions", "stored_total_deductions"),
        ({"net": "3529.51"}, "net_pay", "stored_net_pay"),
        ({"employer_ni": "515.41"}, "employer_ni", "stored_employer_ni"),
        ({"count": 3}, "employee_count", "stored_employee_count"),
    ],
)
def test_each_pair_that_disagrees_stops_the_export(
    override: dict[str, object], column: str, stored_column: str
) -> None:
    base = {
        "gross": "4300.00", "deductions": "770.50", "net": "3529.50",
        "employer_ni": "515.40", "count": 2,
    }
    run = RunEvidence(header(**{**base, **override}), tuple(two_employees()))  # type: ignore[arg-type]
    with pytest.raises(EvidenceTieBackError, match=CHECK_TIE_BACK) as error:
        tie_back(run)
    assert f"{column} " in str(error.value) and stored_column in str(error.value)


def test_every_disagreeing_pair_is_named_in_one_error() -> None:
    run = RunEvidence(header(gross="1.00", net="1.00", count=9), tuple(two_employees()))
    with pytest.raises(EvidenceTieBackError) as caught:
        tie_back(run)
    message = str(caught.value)
    for stored_column in ("stored_gross_pay", "stored_total_deductions", "stored_net_pay"):
        assert stored_column in message
    assert "stored_employee_count" in message
