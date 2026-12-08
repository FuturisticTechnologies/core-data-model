# SSP and SMP eligibility audit by employee

Owner: Data Analyst. Ticket SNOV-460. Reference implementation:
`backend/app/core/statutory_eligibility_audit.py`. The worked example is
[`statutory-eligibility-audit-example.csv`](./statutory-eligibility-audit-example.csv).

This task is based on the statutory payment reference data (SNOV-442), the statutory
pay recovery work ([statutory pay recovery](./statutory-pay-recovery-report.md)) and the
[reference data change log](./reference-data-change-log.md). It checks the eligibility
test for each employee with a statutory payment against the rates in force for the
payment's period, and lists the employees whose result changed after the 2026/27 data
was loaded.

## 1. What it does

1. For each employee with a statutory payment, checks the earnings test against the
   lower earnings limit (LEL) in force for that period.
2. Lists the employees whose eligibility result changed after the 2026/27 data load.
3. Records the reason for each change.

## 2. The test

The test is on **average weekly earnings** (AWE) against the **LEL**, the
`LEL_WEEKLY` row in force on the payment's **test date**.

| Scheme | Rule |
|---|---|
| SMP and SPP | Eligible if AWE is **at or above** the LEL in force on the test date. Exactly at the limit is eligible |
| SSP, test date up to 5 April 2026 | The same test |
| SSP, test date from 6 April 2026 | **No earnings test.** SSP is payable from the first day and no longer depends on earnings, so every worker meets it on earnings |

The SSP change is from the Employment Rights Act 2025, in force from 6 April 2026, and
is described in the government's
[statutory sick pay factsheet](https://www.gov.uk/government/publications/employment-rights-bill-factsheets/statutory-sick-pay).
It is why the reference data records SSP waiting days as 0 for 2026/27. Other SSP
conditions (such as notification and the maximum 28 weeks) are not part of this earnings
test.

## 3. Results

| Result | Meaning |
|---|---|
| `eligible` | The earnings test is met, or no longer applies |
| `not_eligible` | AWE is below the LEL |
| `not_testable` | **No LEL row is in force** for the test date, so the test cannot be run |

`not_testable` is deliberate. If the LEL for a period is not in the data, comparing
earnings with the last known figure would be a guess that could pay or withhold
statutory pay wrongly. The audit says it cannot test instead. If two rows cover the
same day the audit stops, because the data is broken.

## 4. Before and after the 2026/27 load

Each payment is tested twice:

| Test | Reference data used | Rules |
|---|---|---|
| **Before the load** | Only the rows that were already loaded (before 2026/27). The most recent LEL is carried forward, because that is all a system without the new year's rows can do | SSP has the earnings test throughout |
| **After the load** | All rows, with the LEL in force for the test date and no carrying forward | SSP has no earnings test from 6 April 2026 |

An employee **changed** if the two results differ. A payment whose result is the same
has no reason recorded.

## 5. Reasons for a change

| Reason | Meaning |
|---|---|
| `ssp_earnings_test_removed` | An SSP payment from 6 April 2026 is now eligible without an earnings test |
| `lel_not_loaded_for_the_period` | After the load there is no LEL for the period, so the result is now `not_testable` |
| `lel_changed` | A different LEL applies after the load and moves AWE across it (the old and new limits are in the export) |
| `other` | A change none of the above explains, for a person to look at |

## 6. What the real reference data gives

The reference data in this repository has the 2025/26 LEL (£125.00 a week) and **no
2026/27 LEL**. The 2026/27 figure was left out because it had not been confirmed, and
the [change log](./reference-data-change-log.md) reports this as finding `REF-COV-01`.

So for payments with a test date in 2026/27:

- **SSP** is not affected by the missing LEL. The earnings test has gone, so the result
  is `eligible`, and any SSP employee who was below £125.00 and was not eligible before
  is now eligible (`ssp_earnings_test_removed`).
- **SMP and SPP cannot be tested.** Every one changes to `not_testable`
  (`lel_not_loaded_for_the_period`), whether it was eligible or not before.

The worked example has seven payments:

| Employee | Scheme | Test date | AWE | Before | After | Reason |
|---|---|---|---|---|---|---|
| E1 | SSP | 10 Mar 2026 | 120.00 | not eligible | not eligible | |
| E2 | SSP | 12 May 2026 | 110.00 | not eligible | eligible | SSP earnings test removed |
| E3 | SSP | 12 May 2026 | 300.00 | eligible | eligible | |
| E4 | SMP | 2 Feb 2026 | 200.00 | eligible | eligible | |
| E5 | SMP | 1 Jun 2026 | 200.00 | eligible | not testable | LEL not loaded for the period |
| E6 | SPP | 1 Jul 2026 | 100.00 | not eligible | not testable | LEL not loaded for the period |
| E7 | SMP | 30 Mar 2026 | 120.00 | not eligible | not eligible | |

Three employees changed. The two SMP and SPP changes will go away, or turn into real
eligibility results, when the 2026/27 LEL is seeded. A test fails when that happens, to
prompt this page and the example to be updated.

## 7. Export

`audit_csv` writes the shared finance CSV (UTF-8 with a byte-order mark, every field
quoted, LF line endings, money to two places). One row per payment, ordered by employee.

| Column | Meaning |
|---|---|
| `employee_id`, `payment_id`, `scheme`, `test_date` | The payment |
| `average_weekly_earnings` | The earnings tested |
| `lel_before`, `result_before` | The LEL used and the result before the load. LEL empty when none applied |
| `lel_after`, `result_after` | The same after the load |
| `changed` | `yes` or `no` |
| `reason` | The reason for a change; empty when unchanged |

`changes_only` gives just the employees whose result changed.

## 8. Known gaps

1. **The 2026/27 LEL is missing.** Until it is seeded, SMP and SPP in 2026/27 cannot be
   tested. This is the largest gap, and it is in the reference data, not the audit.
2. **Test date is supplied.** For SMP and SPP the qualifying date comes from the
   expected week of childbirth or the matching date; this audit takes the date it is given.
3. **Only the earnings test.** Length of service, notice, and the other eligibility
   conditions are separate tests.
4. **Transitional SSP rules** (an absence that began before 6 April 2026 and continued
   after it) are not modelled. The test date decides the rule.
5. **The "before" result is reconstructed.** It is what the rules and last known LEL
   would have given, not a record of what the system actually decided at the time.

## 9. Acceptance

- Each employee with a statutory payment has the eligibility test checked against the rates
  in force for that period.
- Employees whose eligibility result changed after the 2026/27 data load are listed.
- The reason for each change is recorded.
