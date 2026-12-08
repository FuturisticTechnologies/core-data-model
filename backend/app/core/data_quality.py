"""Tenant isolation and record validity data quality checks.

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

The same blind spot applies to field validation. The request schemas reject a
malformed NI number or a negative salary, but only on the way in through the
API: an import, a backfill or a hand-edited row never meets them. The DQ
checks re-apply those rules to what is actually stored:

* is every NI number in the format HMRC will accept
* is any person on a tenant's books twice under a differently written NI number
* are contract salary and hours within the range the schema allows
* does every closed contract end on or after the day it started

They are counts, not samples. A check either finds nothing or it names how
much there is to look at.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass

from sqlalchemy import Connection, Row, text
from sqlalchemy import inspect as sa_inspect

from app.models.base import Base
from app.schemas.employee import NI_NUMBER_RE

#: Tables excluded from the orphan sweep because their tenant column is
#: deliberately releasable — ``idempotency_keys`` keeps the replay record
#: after the tenant is gone, by ``ON DELETE SET NULL``.
NULLABLE_TENANT_TABLES = frozenset({"idempotency_keys"})


@dataclass(frozen=True)
class Check:
    """One assertion, expressed as a count of rows that should not exist.

    Most checks are a single ``COUNT(*)``. A rule the database cannot express
    portably - a regular expression, on SQLite - sets ``row_is_valid``
    instead: ``sql`` then selects the candidate rows and the count is how many
    of them the predicate rejects.
    """

    code: str
    title: str
    sql: str
    row_is_valid: Callable[[Row[tuple[object, ...]]], bool] | None = None
    #: Tables the check reads. If any is missing the check is NOT RUN, not
    #: passed: a schema that lacks the table has not been checked at all.
    requires: tuple[str, ...] = ()
    #: Optional query naming the offending records as ``tenant_id``,
    #: ``pay_run_id`` and ``employee_id`` - identifiers only, never amounts.
    detail_sql: str | None = None


#: How many offending records a FAIL line names before it stops listing them.
DETAIL_LIMIT = 20


@dataclass(frozen=True)
class CheckResult:
    check: Check
    offending_rows: int
    #: Why the check could not run, e.g. a missing table. Set means NOT RUN.
    not_run_reason: str | None = None
    #: Up to ``DETAIL_LIMIT`` identifier tuples, in ``detail_sql`` column order.
    details: tuple[tuple[object, ...], ...] = ()

    @property
    def status(self) -> str:
        if self.not_run_reason is not None:
            return "NOT RUN"
        return "PASS" if self.offending_rows == 0 else "FAIL"

    @property
    def passed(self) -> bool:
        return self.status == "PASS"

    def __str__(self) -> str:
        if self.not_run_reason is not None:
            return f"[NOT RUN] {self.check.code}  {self.check.title}  " f"({self.not_run_reason})"
        detail = "" if self.passed else f"  ({self.offending_rows} rows)"
        return f"[{self.status}] {self.check.code}  {self.check.title}{detail}"

    def detail_lines(self) -> list[str]:
        """One line per named record: tenant, pay run and worker. No figures."""
        lines = [
            "    tenant={} pay_run={} worker={}".format(
                *(value if value is not None else "-" for value in row)
            )
            for row in self.details
        ]
        if self.offending_rows > len(self.details):
            lines.append(f"    ... and {self.offending_rows - len(self.details)} more")
        return lines


def tenant_scoped_tables() -> tuple[str, ...]:
    """Every mapped table carrying a ``tenant_id``, read from the metadata.

    Derived rather than listed: a new tenant-scoped table is covered the day
    it is mapped, which is the only way a list like this stays true.
    """
    return tuple(
        sorted(name for name, table in Base.metadata.tables.items() if "tenant_id" in table.columns)
    )


def _orphan_check(table: str) -> Check:
    # A nullable tenant column is allowed to be NULL but is never allowed to
    # name a tenant that does not exist.
    null_clause = "" if table in NULLABLE_TENANT_TABLES else " OR t.tenant_id IS NULL"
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


def _ni_number_is_valid(row: Row[tuple[object, ...]]) -> bool:
    # Stored values are normalised on the way in, so a lower-case or spaced
    # number is itself a finding: it bypassed the schema to get here.
    value = row[0]
    return isinstance(value, str) and NI_NUMBER_RE.fullmatch(value) is not None


#: The same pattern ``EmployeeBase`` enforces. HMRC rejects an RTI submission
#: carrying a malformed NI number, so this is found here or at pay day.
NI_NUMBER_FORMAT = Check(
    code="DQ-01",
    title="employee NI numbers are in HMRC format",
    sql="SELECT national_insurance_number FROM employees",
    row_is_valid=_ni_number_is_valid,
)

#: The unique constraint compares stored strings exactly, so ``AB123456C`` and
#: ``ab123456c`` both fit under it. Normalised, they are one person paid twice.
#: Counts every row in a duplicated group, since any of them may be the stray.
DUPLICATE_NI_NUMBER = Check(
    code="DQ-02",
    title="no NI number appears twice within a tenant",
    sql=(
        "SELECT COALESCE(SUM(d.n), 0) FROM ("
        "SELECT COUNT(*) AS n FROM employees "
        "GROUP BY tenant_id, UPPER(REPLACE(national_insurance_number, ' ', '')) "
        "HAVING COUNT(*) > 1"
        ") AS d"
    ),
)

#: Mirrors the ``ge=0`` / ``le=168`` bounds on ``EmploymentContractCreate``. A
#: negative salary becomes a negative gross, and every figure derived from it.
CONTRACT_AMOUNTS_IN_RANGE = Check(
    code="DQ-03",
    title="contract salary and weekly hours are within range",
    sql=(
        "SELECT COUNT(*) FROM employment_contracts "
        "WHERE annual_salary < 0 OR weekly_hours < 0 OR weekly_hours > 168"
    ),
)

#: An open-ended contract has no ``effective_to`` and is fine. A closed one that
#: ends before it starts is never in effect, so the employee has no terms.
CONTRACT_DATES_ORDERED = Check(
    code="DQ-04",
    title="employment contracts do not end before they start",
    sql=(
        "SELECT COUNT(*) FROM employment_contracts "
        "WHERE effective_to IS NOT NULL AND effective_to < effective_from"
    ),
)


#: Maximum weeks of each scheme a worker can be paid in one entitlement spell.
#: SSP 28 weeks; SMP 39 weeks (6 at the higher rate + 33 at the flat rate);
#: SPP 2 weeks. The values match ``SEED_ROWS`` in ``statutory_reference``, and
#: ``test_statutory_data_quality`` keeps the two in step.
STATUTORY_MAX_WEEKS: dict[str, int] = {"SSP": 28, "SMP": 39, "SPP": 2}

_STATUTORY_MAX_WEEKS_CTE = (
    "WITH limit_weeks(scheme, max_weeks) AS (VALUES "
    + ", ".join(f"('{scheme}', {weeks})" for scheme, weeks in STATUTORY_MAX_WEEKS.items())
    + ")"
)

#: Each payment must trace to an assessment of that worker, for that scheme,
#: in that run. A payment without one was made without a recorded eligibility.
STATUTORY_ELIGIBILITY_RECORDED = Check(
    code="DQ-05",
    title="every statutory payment has a recorded eligibility assessment",
    requires=("statutory_payments", "eligibility_assessments"),
    sql=(
        "SELECT COUNT(*) FROM statutory_payments AS p "
        "LEFT JOIN eligibility_assessments AS e "
        "ON e.tenant_id = p.tenant_id AND e.employee_id = p.employee_id "
        "AND e.pay_run_id = p.pay_run_id AND e.scheme = p.scheme "
        "WHERE e.id IS NULL"
    ),
    detail_sql=(
        "SELECT p.tenant_id, p.pay_run_id, p.employee_id FROM statutory_payments AS p "
        "LEFT JOIN eligibility_assessments AS e "
        "ON e.tenant_id = p.tenant_id AND e.employee_id = p.employee_id "
        "AND e.pay_run_id = p.pay_run_id AND e.scheme = p.scheme "
        "WHERE e.id IS NULL "
        f"ORDER BY p.tenant_id, p.pay_run_id, p.employee_id LIMIT {DETAIL_LIMIT}"
    ),
)

#: A payment with no tenant, or one naming a tenant that does not exist, is not
#: visible to any tenant's reporting and cannot be attributed in an audit.
STATUTORY_TENANT_RESOLVES = Check(
    code="DQ-06",
    title="every statutory payment belongs to an existing tenant",
    requires=("statutory_payments", "tenants"),
    sql=(
        "SELECT COUNT(*) FROM statutory_payments AS p "
        "LEFT JOIN tenants AS t ON t.id = p.tenant_id "
        "WHERE t.id IS NULL"
    ),
    detail_sql=(
        "SELECT p.tenant_id, p.pay_run_id, p.employee_id FROM statutory_payments AS p "
        "LEFT JOIN tenants AS t ON t.id = p.tenant_id "
        "WHERE t.id IS NULL "
        f"ORDER BY p.pay_run_id, p.employee_id LIMIT {DETAIL_LIMIT}"
    ),
)

#: Entitlement is summed per worker, scheme and spell, so a worker split across
#: two pay runs is still caught. The detail names the latest run in the spell.
_STATUTORY_SPELLS_OVER_LIMIT = (
    _STATUTORY_MAX_WEEKS_CTE + ", spells AS ("
    "SELECT p.tenant_id, p.employee_id, p.scheme, p.entitlement_spell_id, "
    "SUM(p.weeks) AS weeks_paid, MAX(p.pay_run_id) AS pay_run_id "
    "FROM statutory_payments AS p "
    "GROUP BY p.tenant_id, p.employee_id, p.scheme, p.entitlement_spell_id"
    ") SELECT s.tenant_id, s.pay_run_id, s.employee_id FROM spells AS s "
    "JOIN limit_weeks AS m ON m.scheme = s.scheme "
    "WHERE s.weeks_paid > m.max_weeks"
)

STATUTORY_ENTITLEMENT_NOT_EXCEEDED = Check(
    code="DQ-07",
    title="no worker is paid beyond the maximum entitlement for the scheme",
    requires=("statutory_payments",),
    sql=f"SELECT COUNT(*) FROM ({_STATUTORY_SPELLS_OVER_LIMIT}) AS over",
    detail_sql=(
        f"{_STATUTORY_SPELLS_OVER_LIMIT} "
        f"ORDER BY s.tenant_id, s.employee_id LIMIT {DETAIL_LIMIT}"
    ),
)

#: The evidence row is what the payroll ledger says was paid for a run and
#: scheme. The payment lines must add up to it, and a run with lines but no
#: evidence row is a mismatch too. Compared to the penny.
_STATUTORY_TOTAL_MISMATCHES = (
    "WITH keys AS ("
    "SELECT tenant_id, pay_run_id, scheme FROM statutory_payment_evidence "
    "UNION SELECT tenant_id, pay_run_id, scheme FROM statutory_payments"
    "), evidence AS ("
    "SELECT tenant_id, pay_run_id, scheme, SUM(total_amount) AS evidence_total "
    "FROM statutory_payment_evidence GROUP BY tenant_id, pay_run_id, scheme"
    "), lines AS ("
    "SELECT tenant_id, pay_run_id, scheme, SUM(amount) AS line_total "
    "FROM statutory_payments GROUP BY tenant_id, pay_run_id, scheme"
    ") SELECT k.tenant_id, k.pay_run_id FROM keys AS k "
    "LEFT JOIN evidence AS e ON e.tenant_id = k.tenant_id "
    "AND e.pay_run_id = k.pay_run_id AND e.scheme = k.scheme "
    "LEFT JOIN lines AS l ON l.tenant_id = k.tenant_id "
    "AND l.pay_run_id = k.pay_run_id AND l.scheme = k.scheme "
    "WHERE COALESCE(e.evidence_total, 0) <> COALESCE(l.line_total, 0)"
)

STATUTORY_TOTALS_RECONCILE = Check(
    code="DQ-08",
    title="statutory payment evidence totals equal the sum of the payment lines",
    requires=("statutory_payments", "statutory_payment_evidence"),
    sql=f"SELECT COUNT(*) FROM ({_STATUTORY_TOTAL_MISMATCHES}) AS mismatch",
    detail_sql=(
        f"SELECT m.tenant_id, m.pay_run_id, NULL AS employee_id "
        f"FROM ({_STATUTORY_TOTAL_MISMATCHES}) AS m "
        f"ORDER BY m.tenant_id, m.pay_run_id LIMIT {DETAIL_LIMIT}"
    ),
)

#: The statutory checks, in the order they are reported. They are part of the
#: suite, so the scheduled run in ``data-quality.yml`` covers them too.
STATUTORY_CHECKS: tuple[Check, ...] = (
    STATUTORY_ELIGIBILITY_RECORDED,
    STATUTORY_TENANT_RESOLVES,
    STATUTORY_ENTITLEMENT_NOT_EXCEEDED,
    STATUTORY_TOTALS_RECONCILE,
)


def build_checks() -> tuple[Check, ...]:
    """The full suite, in the order it is reported."""
    return (
        *(_orphan_check(table) for table in tenant_scoped_tables()),
        CROSS_TENANT_CONTRACT,
        AUDIT_PRINCIPAL_RESOLVES,
        NI_NUMBER_FORMAT,
        DUPLICATE_NI_NUMBER,
        CONTRACT_AMOUNTS_IN_RANGE,
        CONTRACT_DATES_ORDERED,
        *STATUTORY_CHECKS,
    )


def _count_offending(connection: Connection, check: Check) -> int:
    if check.row_is_valid is None:
        return int(connection.execute(text(check.sql)).scalar_one())
    # Streamed row by row rather than fetched whole; only the count is kept.
    rows = connection.execute(text(check.sql))
    return sum(1 for row in rows if not check.row_is_valid(row))


def _evaluate(connection: Connection, check: Check) -> CheckResult:
    inspector = sa_inspect(connection)
    missing = [table for table in check.requires if not inspector.has_table(table)]
    if missing:
        return CheckResult(
            check=check,
            offending_rows=0,
            not_run_reason="table not found: " + ", ".join(missing),
        )
    count = _count_offending(connection, check)
    details: tuple[tuple[object, ...], ...] = ()
    if count and check.detail_sql is not None:
        details = tuple(tuple(row) for row in connection.execute(text(check.detail_sql)))
    return CheckResult(check=check, offending_rows=count, details=details)


def run_checks(
    connection: Connection,
    checks: Iterable[Check] | None = None,
) -> list[CheckResult]:
    """Run ``checks`` (default: the whole suite) and return one result each.

    A check whose tables are absent is reported NOT RUN rather than failing
    with a database error, so the suite can run against any environment. NOT
    RUN is not a pass: it is listed separately and never hidden.

    Read-only, and takes no locks worth the name, so it is safe against a
    live environment rather than only against a restored copy.
    """
    selected = build_checks() if checks is None else tuple(checks)
    return [_evaluate(connection, check) for check in selected]


def failures(results: list[CheckResult]) -> list[CheckResult]:
    """Checks that ran and found rows that should not exist."""
    return [result for result in results if result.status == "FAIL"]


def not_run(results: list[CheckResult]) -> list[CheckResult]:
    """Checks that could not run, usually because a table is not in this schema."""
    return [result for result in results if result.status == "NOT RUN"]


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
        if result.status == "FAIL":
            for line in result.detail_lines():
                print(line)

    found = failures(results)
    skipped = not_run(results)
    if skipped:
        print(
            f"\n{len(skipped)} check(s) NOT RUN - their tables are not in this schema. "
            "They have not passed."
        )
    if found:
        print(f"\n{len(found)} check(s) found rows that should not exist.")
        return 1
    print(f"\nAll {len(results) - len(skipped)} checks that ran are clean.")
    return 0


if __name__ == "__main__":  # pragma: no cover - entry point
    raise SystemExit(main())
