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
    RunHeader,
    TenantScopeError,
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
