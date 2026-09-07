"""Tenant isolation data quality checks.

Row-level security stops the *application* from reading across tenants. It
says nothing about whether the rows themselves are correctly scoped: a row
written before a policy existed, a backfill run with the session variable
unset, or a foreign key that points at another tenant's record are all
invisible to RLS and all indistinguishable from correct data at the API.

These checks look at the tables directly, with no session tenant set, and
answer three questions the application cannot ask about itself:

* is every tenant-scoped row attached to a tenant that exists
* does every contract belong to the same tenant as its employee
* does every audit entry resolve to a principal we still hold

They are counts, not samples. A check either finds nothing or it names how
much there is to look at.
"""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import Connection, text

from app.models.base import Base

#: Tables excluded from the orphan sweep because their tenant column is
#: deliberately releasable — ``idempotency_keys`` keeps the replay record
#: after the tenant is gone, by ``ON DELETE SET NULL``.
NULLABLE_TENANT_TABLES = frozenset({"idempotency_keys"})


@dataclass(frozen=True)
class Check:
    """One assertion, expressed as a count of rows that should not exist."""

    code: str
    title: str
    sql: str


@dataclass(frozen=True)
class CheckResult:
    check: Check
    offending_rows: int

    @property
    def passed(self) -> bool:
        return self.offending_rows == 0

    def __str__(self) -> str:
        status = "PASS" if self.passed else "FAIL"
        detail = "" if self.passed else f"  ({self.offending_rows} rows)"
        return f"[{status}] {self.check.code}  {self.check.title}{detail}"


def tenant_scoped_tables() -> tuple[str, ...]:
    """Every mapped table carrying a ``tenant_id``, read from the metadata.

    Derived rather than listed: a new tenant-scoped table is covered the day
    it is mapped, which is the only way a list like this stays true.
    """
    return tuple(
        sorted(
            name
            for name, table in Base.metadata.tables.items()
            if "tenant_id" in table.columns
        )
    )


def _orphan_check(table: str) -> Check:
    # A nullable tenant column is allowed to be NULL but is never allowed to
    # name a tenant that does not exist.
    null_clause = (
        "" if table in NULLABLE_TENANT_TABLES else " OR t.tenant_id IS NULL"
    )
    return Check(
        code=f"TI-01/{table}",
        title=f"{table} rows all resolve to an existing tenant",
        sql=(
            f"SELECT COUNT(*) FROM {table} AS t "
            f"LEFT JOIN tenants AS tn ON tn.id = t.tenant_id "
            f"WHERE (t.tenant_id IS NOT NULL AND tn.id IS NULL){null_clause}"
        ),
    )


#: A contract is reachable from its employee, so a mismatch here means one of
#: the two rows is filed under the wrong tenant. Either way a tenant can see a
#: figure that is not theirs.
CROSS_TENANT_CONTRACT = Check(
    code="TI-02",
    title="employment contracts share their employee's tenant",
    sql=(
        "SELECT COUNT(*) FROM employment_contracts AS c "
        "JOIN employees AS e ON e.id = c.employee_id "
        "WHERE c.tenant_id <> e.tenant_id"
    ),
)

#: ``actor_user_id`` is deliberately not a foreign key — the audit log outlives
#: the user. It must still name somebody we hold, or the entry cannot be
#: attributed during an investigation.
AUDIT_PRINCIPAL_RESOLVES = Check(
    code="TI-03",
    title="audit entries resolve to a known principal",
    sql=(
        "SELECT COUNT(*) FROM audit_logs AS a "
        "LEFT JOIN users AS u ON u.id = a.actor_user_id "
        "WHERE a.actor_user_id IS NOT NULL AND u.id IS NULL"
    ),
)


def build_checks() -> tuple[Check, ...]:
    """The full suite, in the order it is reported."""
    return (
        *(_orphan_check(table) for table in tenant_scoped_tables()),
        CROSS_TENANT_CONTRACT,
        AUDIT_PRINCIPAL_RESOLVES,
    )


def run_checks(connection: Connection) -> list[CheckResult]:
    """Run every check against ``connection`` and return one result each.

    Read-only, and takes no locks worth the name, so it is safe against a
    live environment rather than only against a restored copy.
    """
    results: list[CheckResult] = []
    for check in build_checks():
        count = connection.execute(text(check.sql)).scalar_one()
        results.append(CheckResult(check=check, offending_rows=int(count)))
    return results


def failures(results: list[CheckResult]) -> list[CheckResult]:
    return [result for result in results if not result.passed]


def main() -> int:
    """Run the suite against ``DATABASE_URL_SYNC`` and report.

    Exits non-zero when anything is found, so the scheduled job goes red
    rather than reporting a wall of green text nobody reads.
    """
    from sqlalchemy import create_engine

    from app.core.config import get_settings

    engine = create_engine(get_settings().database_url_sync)
    with engine.connect() as connection:
        results = run_checks(connection)

    for result in results:
        print(result)

    found = failures(results)
    if found:
        print(f"\n{len(found)} check(s) found rows that should not exist.")
        return 1
    print(f"\nAll {len(results)} checks clean.")
    return 0


if __name__ == "__main__":  # pragma: no cover - entry point
    raise SystemExit(main())
