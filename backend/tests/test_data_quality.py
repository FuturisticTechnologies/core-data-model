"""Tenant isolation data quality checks (M2-12).

Two halves. The structural tests run without a database and guard the shape of
the suite — a new tenant-scoped table must not silently escape the sweep. The
behavioural tests run the SQL against the test database, once clean and once
with a deliberately broken row, because a check that never fires is a check
nobody has tested.
"""
from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest
from app.core.data_quality import (
    AUDIT_PRINCIPAL_RESOLVES,
    CROSS_TENANT_CONTRACT,
    build_checks,
    failures,
    run_checks,
    tenant_scoped_tables,
)
from fastapi.testclient import TestClient
from sqlalchemy import Connection, create_engine, text


@pytest.fixture
def connection(client: TestClient) -> Iterator[Connection]:
    """A sync connection to the same database the app just built.

    Depends on ``client`` for its side effect: the app creates the schema on
    startup, and these checks have nothing to read until it has.
    """
    from app.core.config import get_settings

    engine = create_engine(get_settings().database_url_sync)
    with engine.connect() as conn:
        yield conn
    engine.dispose()


# ---------------------------------------------------------------- structure


def test_tenant_scoped_tables_are_derived_from_the_metadata() -> None:
    tables = tenant_scoped_tables()
    # Every table that carries a tenant column, whatever else is added later.
    assert "employees" in tables
    assert "employment_contracts" in tables
    assert "user_tenant_roles" in tables
    # And nothing that does not.
    assert "tenants" not in tables
    assert "permissions" not in tables


def test_every_tenant_scoped_table_gets_an_orphan_check() -> None:
    codes = {check.code for check in build_checks()}
    for table in tenant_scoped_tables():
        assert f"TI-01/{table}" in codes


def test_the_named_checks_are_present() -> None:
    codes = {check.code for check in build_checks()}
    assert CROSS_TENANT_CONTRACT.code in codes
    assert AUDIT_PRINCIPAL_RESOLVES.code in codes


def test_check_codes_are_unique() -> None:
    codes = [check.code for check in build_checks()]
    assert len(codes) == len(set(codes))


# --------------------------------------------------------------- behaviour


def test_a_seeded_database_is_clean(connection: Connection) -> None:
    results = run_checks(connection)
    assert results, "the suite must actually run something"
    assert failures(results) == []


def test_an_unresolvable_audit_principal_is_caught(connection: Connection) -> None:
    # actor_user_id is not a foreign key by design, so nothing but this check
    # stands between us and an audit entry we cannot attribute.
    transaction = connection.begin()
    try:
        connection.execute(
            text(
                "INSERT INTO audit_logs "
                "(id, actor_user_id, event_type, entity_type, entity_id, payload) "
                "VALUES (:id, :actor, 'employee.updated', 'employee', :entity, '{}')"
            ),
            {
                "id": str(uuid.uuid4()),
                "actor": str(uuid.uuid4()),  # nobody
                "entity": str(uuid.uuid4()),
            },
        )
        found = failures(run_checks(connection))
        assert [result.check.code for result in found] == [AUDIT_PRINCIPAL_RESOLVES.code]
        assert found[0].offending_rows == 1
    finally:
        transaction.rollback()


def _insert_employee(connection: Connection, tenant_id: str, number: str) -> str:
    employee_id = str(uuid.uuid4())
    connection.execute(
        text(
            "INSERT INTO employees (id, tenant_id, employee_number, first_name, "
            "last_name, email, national_insurance_number, tax_code, ni_category, "
            "employment_start_date, employment_status) "
            "VALUES (:id, :tenant, :number, 'Data', 'Quality', :email, "
            "'AB123456C', '1257L', 'A', '2026-04-06', 'active')"
        ),
        {
            "id": employee_id,
            "tenant": tenant_id,
            "number": number,
            "email": f"{number.lower()}@example.invalid",
        },
    )
    return employee_id


def _insert_tenant(connection: Connection, slug: str) -> str:
    tenant_id = str(uuid.uuid4())
    connection.execute(
        text(
            "INSERT INTO tenants (id, name, legal_name, slug, "
            "default_pay_frequency, status) "
            "VALUES (:id, :name, :name, :slug, 'monthly', 'active')"
        ),
        {"id": tenant_id, "name": f"Tenant {slug}", "slug": slug},
    )
    return tenant_id


def test_a_cross_tenant_contract_is_caught(connection: Connection) -> None:
    """TI-02, the one that can happen in production.

    Both tenant ids are real and both foreign keys are satisfied, so nothing
    in the schema objects. Only the relationship between the two rows is
    wrong - which is exactly the class of fault the constraints cannot see.
    """
    transaction = connection.begin()
    try:
        tenant_a = _insert_tenant(connection, "dq-tenant-a")
        tenant_b = _insert_tenant(connection, "dq-tenant-b")
        employee_id = _insert_employee(connection, tenant_a, "DQ-0002")

        connection.execute(
            text(
                "INSERT INTO employment_contracts (id, tenant_id, employee_id, "
                "contract_type, pay_frequency, effective_from, currency, is_primary) "
                "VALUES (:id, :tenant, :employee, 'permanent', 'monthly', "
                "'2026-04-06', 'GBP', false)"
            ),
            # Filed under B, but the employee belongs to A.
            {"id": str(uuid.uuid4()), "tenant": tenant_b, "employee": employee_id},
        )

        found = failures(run_checks(connection))
        assert [result.check.code for result in found] == [CROSS_TENANT_CONTRACT.code]
        assert found[0].offending_rows == 1
    finally:
        transaction.rollback()


def test_an_orphaned_tenant_row_is_caught(connection: Connection) -> None:
    """TI-01, which needs the foreign key out of the way to demonstrate.

    On Postgres the constraint makes an unknown ``tenant_id`` unreachable
    through normal writes, so this bypasses enforcement for the length of one
    rolled-back transaction. That is not the check being redundant: it fires
    on rows that arrive around the constraint - a restored dump, a COPY with
    triggers disabled, or a table whose constraint was dropped during a
    migration and not put back. Those are precisely the cases nothing else
    would notice.
    """
    transaction = connection.begin()
    try:
        if connection.dialect.name == "postgresql":
            # LOCAL, so the rollback restores enforcement even on failure.
            try:
                connection.execute(
                    text("SET LOCAL session_replication_role = replica")
                )
            except Exception:  # pragma: no cover - depends on grants
                pytest.skip("no rights to bypass foreign key enforcement")

        _insert_employee(connection, str(uuid.uuid4()), "DQ-0001")  # nobody

        found = failures(run_checks(connection))
        assert [result.check.code for result in found] == ["TI-01/employees"]
        assert found[0].offending_rows == 1
    finally:
        transaction.rollback()


def test_foreign_key_enforcement_is_restored_after_the_bypass(
    connection: Connection,
) -> None:
    """The bypass above must not leak into the rest of the session."""
    if connection.dialect.name != "postgresql":
        pytest.skip("nothing to restore - SQLite does not enforce these")

    role = connection.execute(text("SHOW session_replication_role")).scalar_one()
    assert role == "origin"
