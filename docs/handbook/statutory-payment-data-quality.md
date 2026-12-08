# Statutory payment data quality checks

Jira: [SNOV-444](https://futuristic.atlassian.net/browse/SNOV-444) · Milestone M8 · Epic SNOV-292

## Purpose

Find statutory payment records that are mis-scoped or inconsistent by a check,
not by a payroll administrator. The checks run against the stored tables
directly, with no session tenant set, so row-level security cannot hide a bad
row from them.

## The four checks

| Code | Check | Fails when |
|---|---|---|
| DQ-05 | Every statutory payment has a recorded eligibility assessment | A payment has no assessment for the same tenant, worker, pay run and scheme |
| DQ-06 | Every statutory payment belongs to an existing tenant | `tenant_id` is null, or names a tenant that does not exist |
| DQ-07 | No worker is paid beyond the maximum entitlement for the scheme | Weeks paid in one entitlement spell exceed SSP 28, SMP 39 or SPP 2 |
| DQ-08 | Evidence totals equal the sum of the payment lines | Per run and scheme, the evidence total differs from the line total by any amount, or lines exist with no evidence row |

Limits are in `STATUTORY_MAX_WEEKS` (`backend/app/core/data_quality.py`). A test
keeps them equal to the figures seeded by SNOV-442.

## Acceptance criteria to tests

| Acceptance criterion (SNOV-444) | How it is met | Proof |
|---|---|---|
| Checks are runnable against any environment and reported on a schedule | Checks are part of `build_checks()`. `data-quality.yml` runs `python -m app.core.data_quality` daily at 05:41 UTC. A check whose tables are absent reports NOT RUN instead of crashing, so the same job runs on any schema. | `test_missing_tables_are_not_run_and_not_failures` |
| Each failure names the tenant, pay run and worker, without pay figures | Each check has a `detail_sql` that selects only `tenant_id`, `pay_run_id` and `employee_id`. The printed report shows those identifiers and never an amount. | `test_each_failure_names_tenant_run_and_worker_only`, `test_detail_queries_select_identifiers_and_never_amounts` |
| Checks are added to the existing data quality suite | `STATUTORY_CHECKS` is appended to `build_checks()`, so `run_checks`, `failures` and the scheduled report all include them. | `test_statutory_checks_are_part_of_the_suite` |

Each check is also shown to fire on a broken row, as the suite requires: see
`test_statutory_data_quality.py` (one test per check, plus the entitlement
boundary at the limit and one week over, and the penny-difference case).

## Decision: NOT RUN is not a pass

When a table a check needs is missing, the check is reported as
`[NOT RUN]` with the missing table named. It is listed on its own line in the
summary and never counted as a pass. It also does not fail the job.

The alternative was to make missing tables fail the job. That was rejected for
now, because the current schema has none of these tables, so every daily run
would be red from day one with nothing wrong in the data. The trade-off is that
a NOT RUN can sit unnoticed in a green job until the tables land. Please decide
whether the job should fail on NOT RUN once M8 creates the tables.

## Sample output

`statutory-payment-data-quality-example-report.txt` is the report from a sample
database. It has two tenants, a payment with no eligibility assessment, a worker
one week over the SSP limit, and a reconciled SMP run. It shows identifiers only.

## Open items

1. **The tables do not exist yet.** `statutory_payments`,
   `eligibility_assessments`, `statutory_payment_evidence` and the `tenants` join
   are provisional names from `docs/03-data-model.md`. Until M3/M8 create them,
   all four checks report NOT RUN. The SQL must be re-checked against the real
   columns when they land.
2. **Entitlement spell.** DQ-07 assumes each payment carries an
   `entitlement_spell_id` that groups its weeks. The spell rule itself (what
   starts and ends a spell) is not defined in the code and needs an HMRC check.
3. **Evidence source.** DQ-08 assumes a `statutory_payment_evidence` table holds
   the ledger's control totals per run and scheme. The ledger design is not yet
   built.
4. **NOT RUN policy** as set out above.
5. **Run-level checks have no worker.** DQ-08 failures name the run but not a
   worker, because a total does not belong to one worker. The report shows `-`
   for the worker.
6. **Null tenant in DQ-08.** A payment with a null tenant cannot join to any
   evidence row, so DQ-08 does not see it. DQ-06 catches it instead.

## Files

| File | Role |
|---|---|
| `backend/app/core/data_quality.py` | Four checks added, `NOT RUN` status, identifier details, `checks=` option on `run_checks` |
| `backend/tests/test_statutory_data_quality.py` | Behavioural tests on a private SQLite database, plus the sync test for the SQL file |
| `.github/workflows/data-quality.yml` | New test file and SQL file added to the push triggers |
| `docs/handbook/statutory-payment-data-quality.sql` | Analyst copy of the queries, generated from the checks |
| `docs/handbook/statutory-payment-data-quality-example-report.txt` | Example report from sample data |
| `docs/handbook/statutory-payment-data-quality.md` | This spec |
