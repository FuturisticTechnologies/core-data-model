# Tax code history

Owner: Data Analyst. Ticket SNOV-370 (milestone M4, delivery reference M4-06).
The rules are in `backend/app/core/tax_code_history.py`, and the tests in
`backend/tests/test_tax_code_history.py` check them. The source types are in
[`tax-code-sources.csv`](./tax-code-sources.csv), and a worked history file is
in [`tax-code-history-example.csv`](./tax-code-history-example.csv).

## 1. Why

An employee's tax code changes over time: a new P45, a P6 or P9 notice from
HMRC, or a manual correction. Before this, the code lived on the employee record
as a single value, so a June run recalculated in September would silently pick
up the code from September. This change makes the code a dated history, so the
answer to "which code applied on this pay date?" is in the data.

## 2. The record

Each change is one row:

| Field | Meaning |
|---|---|
| `employee_id` | The employee |
| `code` | The tax code, validated against the same pattern as the employee schema (`1257L`, `1100L`, `BR`, `D0`, `D1`, `NT`, `0T`, `K475`, `1257M`, `1257X`) |
| `valid_from` | First day the code applies |
| `valid_to` | Last day it applies; blank = open-ended |
| `source` | `P45`, `P6_P9_NOTICE` or `MANUAL` (see `tax-code-sources.csv`) |
| `source_reference` | The notice reference, P45 details or manual reason |
| `recorded_by` | The acting principal who recorded the change |
| `recorded_at` | When it was recorded |

Codes are stored upper-case. A code is not edited in place: a change is a new
row, and the previous row's `valid_to` is closed.

## 3. Rules

**Overlap is rejected.** Two periods for one employee may not share a day. A
change on 1 July closes the previous period on 30 June. Back-to-back periods are
allowed; overlapping ones are refused on write.

**The code in force is resolved by pay date.** A period covers a date when
`valid_from <= date <= valid_to` (open-ended if blank). A pay run passes its own
pay date, so a June run keeps the June code after a July change.

**Every change is audited.** Each recorded change produces an audit event
(`tax_code.recorded`) with the code, the period, the source, the source
reference and the acting principal. An entry with no acting principal is
refused, so no change can be made anonymously.

**No code means an error, not a default.** If nothing covers the pay date, the
calculation stops. It does not fall back to `1257L`. A silent default is an
underpayment nobody sees.

## 4. Sources

| Source | When it is used | Why it is separate |
|---|---|---|
| `P45` | A new starter brings a code from a previous employer | The employee supplied it |
| `P6_P9_NOTICE` | HMRC issues a notice | HMRC's instruction, which reconciliation must trace back to HMRC |
| `MANUAL` | A correction is keyed by a payroll admin | The one source where a person's typing is the authority |

The separation matters at M6: when HMRC sends a P6, the resulting change must be
distinguishable from one a payroll admin typed in, for audit and reconciliation.

## 5. Acceptance criteria (from SNOV-370)

| Criterion | How it is met | Test |
|---|---|---|
| Overlapping effective periods rejected | `check_new_period` raises `TaxCodeOverlapError`; `find_overlaps` lists clashes | `test_overlapping_periods_are_rejected`, `test_back_to_back_periods_are_allowed` |
| Historical recalculation uses the historical code | `code_in_force` takes the pay date | `test_a_june_run_keeps_the_june_code_after_a_july_change` |
| Every change audited with source and acting principal | `audit_payload` requires both; a missing principal is refused | `test_every_change_has_an_audit_payload_with_source_and_principal`, `test_a_change_with_no_acting_principal_is_refused` |

## 6. Scope

**In this change:** the record rules, overlap and resolution, source validation,
the audit payload, and the reference data.

**Not in this change:**

1. **The table and migration.** The `tax_code_history` table lives in
   `paye-tax-engine`. It should carry a unique key on `(employee_id, valid_from)`
   and an exclusion constraint on overlapping ranges, which is the database-side
   version of the rule here. The overlap check in this module is what runs first,
   so the error is clear.
2. **Writing the audit row.** `audit_payload` builds the event. The audit log is
   append-only (`audit_logs`), so the write happens in the same transaction as the
   history row.
3. **The migration from `employees.tax_code`.** Existing employees have one code
   on the record. Each should become one open-ended `MANUAL` or `P45` row, with
   its `valid_from` set to the employment start date. That backfill is a separate
   step.

## 7. Open items

1. **Repository.** The ticket names `paye-tax-engine`, which is not cloned here.
   The rules and tests are kept in `core-data-model` on
   `feature/SNOV-370-Tax-code-history-with-effective-dating`, to match the other
   M4 work. Confirm before the module is copied across.
2. **Source for backfilled history.** Employees created before this change have no
   recorded source. Decide whether they are backfilled as `MANUAL` with a reason,
   or left with a null source and flagged for review.
3. **Scope of the code pattern.** The pattern accepts `K` codes up to four digits,
   which matches the employee schema. HMRC's full K-code range should be confirmed
   before the engine relies on it.
