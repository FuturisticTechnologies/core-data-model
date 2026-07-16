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
