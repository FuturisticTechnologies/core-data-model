"""Statutory payment data quality checks (SNOV-444).

The four checks read tables that are not in the application schema yet, so the
behavioural tests build those tables in a private in-memory SQLite database and
leave the application database alone. A check that never fires is a check
nobody has tested, so each check is shown both to pass on clean data and to
catch a deliberately broken row.

* DQ-05 every statutory payment has a recorded eligibility assessment
* DQ-06 every statutory payment belongs to an existing tenant
* DQ-07 no worker is paid beyond the maximum entitlement for the scheme
* DQ-08 statutory payment evidence totals equal the sum of the payment lines
"""

from __future__ import annotations

from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest
from app.core.data_quality import (
    DETAIL_LIMIT,
    STATUTORY_CHECKS,
    STATUTORY_MAX_WEEKS,
    build_checks,
    failures,
    not_run,
    run_checks,
)
from app.core.statutory_reference import SEED_ROWS
from sqlalchemy import Connection, create_engine, text

DDL = (
    "CREATE TABLE tenants (id TEXT PRIMARY KEY)",
    "CREATE TABLE statutory_payments ("
    "id TEXT PRIMARY KEY, tenant_id TEXT, pay_run_id TEXT NOT NULL, "
    "employee_id TEXT NOT NULL, scheme TEXT NOT NULL, amount NUMERIC NOT NULL, "
    "weeks NUMERIC NOT NULL, entitlement_spell_id TEXT NOT NULL)",
    "CREATE TABLE eligibility_assessments ("
    "id TEXT PRIMARY KEY, tenant_id TEXT, employee_id TEXT, pay_run_id TEXT, scheme TEXT)",
    "CREATE TABLE statutory_payment_evidence ("
    "tenant_id TEXT, pay_run_id TEXT, scheme TEXT, total_amount NUMERIC, "
    "PRIMARY KEY (tenant_id, pay_run_id, scheme))",
)


@pytest.fixture
def bare_connection() -> Iterator[Connection]:
    """A database with none of the statutory tables."""
    engine = create_engine("sqlite://")
    with engine.connect() as connection:
        yield connection
    engine.dispose()


@pytest.fixture
def connection() -> Iterator[Connection]:
    """A database with the statutory tables and two tenants, and no rows."""
    engine = create_engine("sqlite://")
    with engine.connect() as conn:
        for statement in DDL:
            conn.execute(text(statement))
        conn.execute(text("INSERT INTO tenants (id) VALUES ('T1'), ('T2')"))
        yield conn
    engine.dispose()


_counter = 0


def _next_id() -> str:
    global _counter
    _counter += 1
    return f"row-{_counter}"


def add_payment(
    conn: Connection,
    *,
    tenant: str | None = "T1",
    run: str = "R1",
    employee: str = "E1",
    scheme: str = "SMP",
    amount: float = 1000.0,
    weeks: float = 1,
    spell: str = "S1",
) -> None:
    conn.execute(
        text(
            "INSERT INTO statutory_payments VALUES "
            "(:id, :tenant, :run, :employee, :scheme, :amount, :weeks, :spell)"
        ),
        {
            "id": _next_id(),
            "tenant": tenant,
            "run": run,
            "employee": employee,
            "scheme": scheme,
            "amount": amount,
            "weeks": weeks,
            "spell": spell,
        },
    )


def add_assessment(
    conn: Connection,
    *,
    tenant: str = "T1",
    run: str = "R1",
    employee: str = "E1",
    scheme: str = "SMP",
) -> None:
    conn.execute(
        text(
            "INSERT INTO eligibility_assessments VALUES " "(:id, :tenant, :employee, :run, :scheme)"
        ),
        {"id": _next_id(), "tenant": tenant, "employee": employee, "run": run, "scheme": scheme},
    )


def add_evidence(
    conn: Connection,
    *,
    tenant: str = "T1",
    run: str = "R1",
    scheme: str = "SMP",
    total: float,
) -> None:
    conn.execute(
        text("INSERT INTO statutory_payment_evidence VALUES (:tenant, :run, :scheme, :total)"),
        {"tenant": tenant, "run": run, "scheme": scheme, "total": total},
    )


def by_code(conn: Connection) -> dict[str, Any]:
    return {result.check.code: result for result in run_checks(conn, checks=STATUTORY_CHECKS)}


def clean_run(conn: Connection) -> None:
    """One payment, fully evidenced, plus a zero run with evidence of 0.00."""
    add_assessment(conn, run="R1", employee="E1", scheme="SMP")
    add_payment(conn, run="R1", employee="E1", scheme="SMP", amount=1000.0, weeks=2)
    add_evidence(conn, run="R1", scheme="SMP", total=1000.0)
    add_evidence(conn, run="R0", scheme="SSP", total=0.0)


# --------------------------------------------------------------- structure


def test_statutory_checks_are_part_of_the_suite() -> None:
    codes = [check.code for check in build_checks()]
    for check in STATUTORY_CHECKS:
        assert codes.count(check.code) == 1
    assert [check.code for check in STATUTORY_CHECKS] == ["DQ-05", "DQ-06", "DQ-07", "DQ-08"]


def test_max_weeks_match_the_seeded_statutory_reference() -> None:
    # The entitlement check uses constants so it can run without the reference
    # table. This keeps them equal to the figures SNOV-442 seeds.
    def seeded(code: str, tax_year: str) -> Decimal:
        (row,) = (r for r in SEED_ROWS if r["code"] == code and r["tax_year"] == tax_year)
        return Decimal(str(row["value"]))

    for tax_year in ("2025/26", "2026/27"):
        assert seeded("SSP_MAX_WEEKS", tax_year) == STATUTORY_MAX_WEEKS["SSP"]
        assert seeded("SPP_MAX_WEEKS", tax_year) == STATUTORY_MAX_WEEKS["SPP"]
        smp = seeded("SMP_PERCENT_WEEKS", tax_year) + seeded("SMP_FLAT_WEEKS", tax_year)
        assert smp == STATUTORY_MAX_WEEKS["SMP"]


# ------------------------------------------------------- not run is not pass


def test_missing_tables_are_not_run_and_not_failures(bare_connection: Connection) -> None:
    results = run_checks(bare_connection, checks=STATUTORY_CHECKS)

    assert failures(results) == []
    assert len(not_run(results)) == len(STATUTORY_CHECKS)
    for result in not_run(results):
        assert result.not_run_reason is not None
        assert result.not_run_reason.startswith("table not found: ")
        assert result.passed is False


def test_not_run_is_reported_as_not_run_not_pass(bare_connection: Connection) -> None:
    result = run_checks(bare_connection, checks=[STATUTORY_CHECKS[0]])[0]

    assert str(result).startswith("[NOT RUN] DQ-05")
    assert "PASS" not in str(result)


# ---------------------------------------------------------- clean data passes


def test_clean_data_passes_every_check(connection: Connection) -> None:
    clean_run(connection)

    results = by_code(connection)

    assert failures(list(results.values())) == []
    assert all(result.status == "PASS" for result in results.values())


def test_a_zero_run_with_zero_evidence_passes(connection: Connection) -> None:
    # A run with no statutory payments and evidence of 0.00 is a genuine zero.
    add_evidence(connection, run="R9", scheme="SPP", total=0.0)

    assert by_code(connection)["DQ-08"].status == "PASS"


# ---------------------------------------------------------- each check fires


def test_payment_without_eligibility_is_caught(connection: Connection) -> None:
    add_payment(connection, run="R1", employee="E1", scheme="SMP")
    add_evidence(connection, run="R1", scheme="SMP", total=1000.0)

    result = by_code(connection)["DQ-05"]

    assert result.status == "FAIL"
    assert result.offending_rows == 1
    assert result.details == (("T1", "R1", "E1"),)


def test_payment_for_the_wrong_scheme_is_not_matched_to_an_assessment(
    connection: Connection,
) -> None:
    add_assessment(connection, run="R1", employee="E1", scheme="SSP")
    add_payment(connection, run="R1", employee="E1", scheme="SMP")

    assert by_code(connection)["DQ-05"].status == "FAIL"


@pytest.mark.parametrize("tenant", [None, "T9"], ids=["null-tenant", "unknown-tenant"])
def test_payment_with_no_resolvable_tenant_is_caught(
    connection: Connection, tenant: str | None
) -> None:
    add_payment(connection, tenant=tenant, run="R1", employee="E1")

    result = by_code(connection)["DQ-06"]

    assert result.status == "FAIL"
    assert result.offending_rows == 1


@pytest.mark.parametrize(("scheme", "limit"), sorted(STATUTORY_MAX_WEEKS.items()))
def test_a_worker_at_the_entitlement_limit_passes(
    connection: Connection, scheme: str, limit: int
) -> None:
    add_payment(connection, scheme=scheme, weeks=limit, spell="S1")

    assert by_code(connection)["DQ-07"].status == "PASS"


@pytest.mark.parametrize(("scheme", "limit"), sorted(STATUTORY_MAX_WEEKS.items()))
def test_a_worker_one_week_over_the_entitlement_is_caught(
    connection: Connection, scheme: str, limit: int
) -> None:
    add_payment(connection, scheme=scheme, weeks=limit + 1, spell="S1")

    result = by_code(connection)["DQ-07"]

    assert result.status == "FAIL"
    assert result.details == (("T1", "R1", "E1"),)


def test_entitlement_is_summed_across_pay_runs_in_one_spell(connection: Connection) -> None:
    # 20 weeks in one run and 9 in the next is 29 SSP weeks: one over.
    add_payment(connection, run="R1", scheme="SSP", weeks=20, spell="S1")
    add_payment(connection, run="R2", scheme="SSP", weeks=9, spell="S1")

    result = by_code(connection)["DQ-07"]

    assert result.status == "FAIL"
    assert result.details == (("T1", "R2", "E1"),)


def test_separate_spells_are_not_added_together(connection: Connection) -> None:
    add_payment(connection, run="R1", scheme="SSP", weeks=20, spell="S1")
    add_payment(connection, run="R2", scheme="SSP", weeks=20, spell="S2")

    assert by_code(connection)["DQ-07"].status == "PASS"


def test_a_penny_difference_from_evidence_is_caught(connection: Connection) -> None:
    add_payment(connection, run="R1", scheme="SMP", amount=1000.0)
    add_evidence(connection, run="R1", scheme="SMP", total=1000.01)

    result = by_code(connection)["DQ-08"]

    assert result.status == "FAIL"
    assert result.offending_rows == 1


def test_payment_lines_with_no_evidence_row_are_caught(connection: Connection) -> None:
    add_payment(connection, run="R7", scheme="SPP", amount=194.25)

    result = by_code(connection)["DQ-08"]

    assert result.status == "FAIL"
    assert result.details == (("T1", "R7", None),)
    assert result.detail_lines() == ["    tenant=T1 pay_run=R7 worker=-"]


# -------------------------------------------------- what a failure reports


def _broken_database(conn: Connection) -> None:
    """One deliberate break for each of the four checks."""
    add_payment(conn, tenant=None, run="R1", employee="E1", scheme="SSP", weeks=40)
    add_evidence(conn, run="R1", scheme="SSP", total=999.0)


def test_each_failure_names_tenant_run_and_worker_only(connection: Connection) -> None:
    _broken_database(connection)

    for code in ("DQ-05", "DQ-06", "DQ-07", "DQ-08"):
        assert by_code(connection)[code].status == "FAIL", code

    for result in by_code(connection).values():
        for row in result.details:
            assert len(row) == 3
    for line in by_code(connection)["DQ-05"].detail_lines():
        assert line.strip().startswith("tenant=")
        assert "1000" not in line and "999" not in line


def test_detail_queries_select_identifiers_and_never_amounts(connection: Connection) -> None:
    _broken_database(connection)

    for check in STATUTORY_CHECKS:
        assert check.detail_sql is not None
        columns = list(connection.execute(text(check.detail_sql)).keys())
        assert columns == ["tenant_id", "pay_run_id", "employee_id"], check.code


def test_analyst_sql_file_is_in_step_with_the_checks() -> None:
    # The handbook SQL is generated from the checks. If one changes without the
    # other, an analyst runs a query that is not the one the job runs.
    from pathlib import Path

    path = (
        Path(__file__).resolve().parents[2]
        / "docs"
        / "handbook"
        / "statutory-payment-data-quality.sql"
    )
    document = " ".join(path.read_text(encoding="utf-8").split())
    for check in STATUTORY_CHECKS:
        assert " ".join(check.sql.split()) in document, check.code
        assert check.detail_sql is not None
        assert " ".join(check.detail_sql.split()) in document, check.code


def test_long_failure_lists_are_truncated_with_a_count(connection: Connection) -> None:
    for index in range(DETAIL_LIMIT + 5):
        add_payment(connection, run="R1", employee=f"E{index:03d}", scheme="SMP")

    result = by_code(connection)["DQ-05"]
    lines = result.detail_lines()

    assert result.offending_rows == DETAIL_LIMIT + 5
    assert len(result.details) == DETAIL_LIMIT
    assert lines[-1] == "    ... and 5 more"
