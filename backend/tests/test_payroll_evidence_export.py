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
    EXPORT_COLUMNS,
    EvidenceError,
    EvidenceExport,
    EvidenceLine,
    EvidenceTieBackError,
    ExportRecord,
    RunEvidence,
    RunHeader,
    TenantScopeError,
    build_evidence_export,
    control_for,
    register_export,
    run_rows,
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


HANDBOOK = Path(__file__).resolve().parents[2] / "docs" / "handbook"
SPEC_COLUMNS = HANDBOOK / "reconciliation-export-columns.csv"


def _spec_columns() -> list[str]:
    with SPEC_COLUMNS.open(encoding="utf-8", newline="") as handle:
        return [row["column"] for row in csv.DictReader(handle)]


def test_the_first_twenty_columns_are_exactly_the_reconciliation_export_spec() -> None:
    assert list(EXPORT_COLUMNS[:20]) == _spec_columns()


def test_columns_after_the_spec_are_added_not_reordered() -> None:
    assert EXPORT_COLUMNS[19] == "ledger_entry_hash"
    assert len(EXPORT_COLUMNS) == len(set(EXPORT_COLUMNS))
    assert EXPORT_COLUMNS[-2:] == ("produced_by", "produced_at")


def _rows() -> list[dict[str, str]]:
    return run_rows(make_run("R-1", two_employees()), "payroll.admin", "2026-08-07T09:30:15Z")


def test_one_row_per_employee_then_a_control_row() -> None:
    rows = _rows()
    assert [r["row_type"] for r in rows] == ["employee", "employee", "control"]
    assert [r["employee_number"] for r in rows[:2]] == ["EMP-001", "EMP-002"]


def test_employee_rows_carry_the_evidence_and_its_sources() -> None:
    row = _rows()[0]
    assert row["tax_code"] == "1257L" and row["tax_code_source"] == "P45"
    assert row["ni_category"] == "A" and row["ni_category_source"] == "EMPLOYEE_RECORD"
    assert row["ni_primary_threshold"] == "1048.00"
    assert row["ni_secondary_threshold"] == "417.00"
    assert row["ni_upper_earnings_limit"] == "4189.00"
    assert row["ni_thresholds_source"] == "NI_2026_27"


def test_employee_rows_leave_control_only_cells_empty() -> None:
    row = _rows()[0]
    for column in ("employee_count", "stored_gross_pay", "stored_net_pay", "tie_back"):
        assert row.get(column, "") == ""


def test_control_row_has_sums_and_stored_totals_side_by_side_and_passes() -> None:
    control = _rows()[-1]
    assert control["gross_pay"] == control["stored_gross_pay"] == "4300.00"
    assert control["total_deductions"] == control["stored_total_deductions"] == "770.50"
    assert control["net_pay"] == control["stored_net_pay"] == "3529.50"
    assert control["employer_ni"] == control["stored_employer_ni"] == "515.40"
    assert control["employee_count"] == control["stored_employee_count"] == "2"
    assert control["tie_back"] == "PASS"


def test_control_row_leaves_employee_and_evidence_cells_empty() -> None:
    control = _rows()[-1]
    for column in ("employee_number", "employee_name", "tax_code", "ni_category"):
        assert control.get(column, "") == ""


def test_every_row_carries_the_run_ledger_hash_and_who_and_when() -> None:
    for row in _rows():
        assert row["ledger_entry_hash"] == LEDGER_HASH
        assert row["produced_by"] == "payroll.admin"
        assert row["produced_at"] == "2026-08-07T09:30:15Z"
        assert row["currency"] == "GBP" and row["calculation_version"] == "m5-basic-v1"


def test_statutory_and_pension_cells_are_empty_until_the_data_exists() -> None:
    for row in _rows():
        assert row["statutory_pay"] == "" and row["employee_pension"] == ""


def test_statutory_and_pension_cells_fill_when_every_line_has_them() -> None:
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
    rows = run_rows(make_run("R-1", lines), "payroll.admin", "2026-08-07T09:30:15Z")
    assert rows[0]["statutory_pay"] == "40.00" and rows[1]["statutory_pay"] == "0.00"
    assert rows[-1]["statutory_pay"] == "40.00"
    assert rows[-1]["employer_pension"] == "22.50"


def test_run_rows_refuses_a_run_that_does_not_tie_back() -> None:
    run = RunEvidence(header(gross="1.00"), tuple(two_employees()))
    with pytest.raises(EvidenceTieBackError):
        run_rows(run, "payroll.admin", "2026-08-07T09:30:15Z")


def export(
    runs: list[RunEvidence] | None = None,
    *,
    tenant: str = TENANT,
    export_id: str = "EXP-1",
    produced_at: datetime = PRODUCED_AT,
    produced_by: str = "payroll.admin",
    period: tuple[date, date] = PERIOD,
) -> EvidenceExport:
    return build_evidence_export(
        tenant,
        *period,
        runs if runs is not None else [make_run("R-1", two_employees())],
        export_id=export_id,
        produced_by=produced_by,
        produced_at=produced_at,
    )


def _parsed(result: EvidenceExport) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(result.content.decode("utf-8-sig"))))


def test_the_file_is_utf8_with_a_bom_and_every_field_is_quoted() -> None:
    content = export().content
    assert content.startswith(b"\xef\xbb\xbf")
    text = content.decode("utf-8-sig")
    assert "\r" not in text
    assert all(row.startswith('"') and row.endswith('"') for row in text.splitlines())


def test_the_header_row_is_the_export_columns() -> None:
    first = export().content.decode("utf-8-sig").splitlines()[0]
    assert next(csv.reader([first])) == list(EXPORT_COLUMNS)


def test_two_runs_each_get_employee_rows_then_their_own_control_row() -> None:
    runs = [
        make_run("R-2", [line("R-2", "E1", "100.00", "10.00")]),
        make_run("R-1", two_employees()),
    ]
    rows = _parsed(export(runs))
    assert [(r["pay_run_id"], r["row_type"]) for r in rows] == [
        ("R-1", "employee"), ("R-1", "employee"), ("R-1", "control"),
        ("R-2", "employee"), ("R-2", "control"),
    ]


def test_a_run_that_does_not_tie_back_produces_no_file() -> None:
    bad = RunEvidence(header(gross="1.00"), tuple(two_employees()))
    with pytest.raises(EvidenceTieBackError):
        export([make_run("R-0", [line("R-0", "E1", "1.00", "0")]), bad])


def test_a_period_with_no_runs_is_refused_not_exported_empty() -> None:
    with pytest.raises(EvidenceError, match="no pay runs"):
        export([])


def test_the_export_is_tenant_scoped() -> None:
    foreign = make_run("R-9", [line("R-9", "E1", "1.00", "0")], tenant=OTHER_TENANT)
    with pytest.raises(TenantScopeError, match="another tenant"):
        export([make_run("R-1", two_employees()), foreign])


def test_a_run_for_another_period_is_refused() -> None:
    earlier = (date(2026, 6, 6), date(2026, 7, 5))
    other = make_run("R-5", [line("R-5", "E1", "1.00", "0")], period=earlier)
    with pytest.raises(EvidenceError, match="not 2026-07-06 to 2026-08-05"):
        export([other])


def test_a_run_given_twice_is_refused() -> None:
    run = make_run("R-1", two_employees())
    with pytest.raises(EvidenceError, match="given twice"):
        export([run, run])


def test_the_record_says_who_produced_it_and_when_in_utc() -> None:
    plus_two = timezone(timedelta(hours=2))
    result = export(produced_at=datetime(2026, 8, 7, 11, 30, 15, tzinfo=plus_two))
    assert result.record.produced_by == "payroll.admin"
    assert result.record.produced_at == datetime(2026, 8, 7, 9, 30, 15, tzinfo=UTC)
    assert _parsed(result)[0]["produced_at"] == "2026-08-07T09:30:15Z"


def test_producer_and_a_timezone_aware_time_are_required() -> None:
    with pytest.raises(EvidenceError, match="timezone-aware"):
        export(produced_at=datetime(2026, 8, 7, 9, 30))
    with pytest.raises(EvidenceError, match="produced_by"):
        export(produced_by=" ")


def test_the_record_describes_the_file() -> None:
    result = export()
    record = result.record
    assert record.tenant_id == TENANT and record.pay_run_ids == ("R-1",)
    assert (record.period_start, record.period_end) == PERIOD
    assert record.row_count == 3 == len(_parsed(result))
    assert record.content_sha256 == hashlib.sha256(result.content).hexdigest()
    assert record.supersedes is None


def record(
    export_id: str, *, tenant: str = TENANT, period: tuple[date, date] = PERIOD
) -> ExportRecord:
    return ExportRecord(
        export_id=export_id,
        tenant_id=tenant,
        period_start=period[0],
        period_end=period[1],
        pay_run_ids=("R-1",),
        produced_by="payroll.admin",
        produced_at=PRODUCED_AT,
        row_count=3,
        content_sha256="0" * 64,
    )


def test_the_first_export_for_a_period_is_added() -> None:
    registry, replaced = register_export([], record("EXP-1"))
    assert [r.export_id for r in registry] == ["EXP-1"] and replaced is None


def test_a_re_run_for_the_same_period_replaces_the_earlier_export() -> None:
    registry, _ = register_export([], record("EXP-1"))
    registry, replaced = register_export(registry, record("EXP-2"))
    assert [r.export_id for r in registry] == ["EXP-2"]
    assert replaced is not None and replaced.export_id == "EXP-1"
    assert registry[0].supersedes == "EXP-1"


def test_repeated_re_runs_never_accumulate() -> None:
    registry: list[ExportRecord] = []
    for number in range(1, 6):
        registry, _ = register_export(registry, record(f"EXP-{number}"))
    assert len(registry) == 1 and registry[0].supersedes == "EXP-4"


def test_another_period_is_kept() -> None:
    june = (date(2026, 6, 6), date(2026, 7, 5))
    registry, _ = register_export([record("EXP-J", period=june)], record("EXP-1"))
    assert sorted(r.export_id for r in registry) == ["EXP-1", "EXP-J"]


def test_another_tenants_export_for_the_same_period_is_left_alone() -> None:
    theirs = record("EXP-T2", tenant=OTHER_TENANT)
    registry, replaced = register_export([theirs], record("EXP-1"))
    assert replaced is None
    assert sorted(r.export_id for r in registry) == ["EXP-1", "EXP-T2"]
    assert theirs in registry


def test_a_registry_that_already_holds_two_for_one_period_is_refused() -> None:
    with pytest.raises(EvidenceError, match="must be one"):
        register_export([record("EXP-1"), record("EXP-2")], record("EXP-3"))


ROOT = Path(__file__).resolve().parents[2]
COLUMNS_FILE = ROOT / "docs" / "handbook" / "payroll-evidence-export-columns.csv"
EXAMPLE_FILE = ROOT / "docs" / "handbook" / "payroll-evidence-export-example.csv"
NI_REFERENCE = ROOT / "docs" / "handbook" / "ni-reference-data.csv"


def example_bytes() -> bytes:
    """The worked example: two employees with statutory and pension data, one run."""
    lines = [
        line("R-2026-07", "EMP-001", "2500.00", "450.00", employer_ni="300.00", statutory="0.00",
             employee_pension="125.00", employer_pension="75.00"),
        line("R-2026-07", "EMP-002", "1800.00", "320.50", employer_ni="215.40", statutory="450.00",
             employee_pension="90.00", employer_pension="54.00", tax_code="1100L"),
    ]
    return export([make_run("R-2026-07", lines)], export_id="EXP-EXAMPLE").content


def test_columns_file_matches_the_export_columns() -> None:
    with COLUMNS_FILE.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert [r["column"] for r in rows] == list(EXPORT_COLUMNS)
    assert [int(r["position"]) for r in rows] == list(range(1, len(EXPORT_COLUMNS) + 1))


def test_worked_example_is_what_the_export_produces() -> None:
    text = EXAMPLE_FILE.read_bytes().decode("utf-8-sig")
    expected = "\n".join(text.splitlines()) + "\n"
    assert example_bytes().decode("utf-8-sig") == expected


def test_thresholds_in_the_example_are_the_reference_data_for_the_payment_date() -> None:
    from app.core.ni_reference import load_thresholds, threshold_in_force

    with NI_REFERENCE.open(encoding="utf-8", newline="") as handle:
        thresholds = load_thresholds(csv.DictReader(handle))
    sample = line("R-1", "E1", "100.00", "10.00")
    on = date(2026, 7, 31)
    assert threshold_in_force(thresholds, "PT", "monthly", on).value == (
        sample.ni_primary_threshold
    )
    assert threshold_in_force(thresholds, "ST", "monthly", on).value == (
        sample.ni_secondary_threshold
    )
    assert threshold_in_force(thresholds, "UEL", "monthly", on).value == (
        sample.ni_upper_earnings_limit
    )
