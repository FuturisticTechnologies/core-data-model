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
