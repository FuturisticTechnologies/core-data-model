# Before and after check for pay run totals on a reference data change

Owner: Data Analyst. Ticket SNOV-461. Reference implementation:
`backend/app/core/reference_change_regression.py`. The worked example is
[`reference-change-regression-example.csv`](./reference-change-regression-example.csv).

This task is based on the regression test pack and the reference data tickets
([reference data change log](./reference-data-change-log.md),
[PAYE reference data](./paye-reference-data.md), [NI reference data](./ni-reference-data.md)).
A reference data change should only move the pay runs it applies to. This check re-runs a
sample of closed pay runs after each change and shows which totals moved and why.

## 1. What it does

1. Re-runs a sample of closed pay runs after each reference data change.
2. Compares the gross, tax, NI and statutory totals with the stored results.
3. Records any difference and the reference row that caused it.

## 2. Totals compared

| Measure | Meaning | Reference data that can move it |
|---|---|---|
| `gross` | Gross pay | None. No reference row changes gross pay, so a difference here is always a defect |
| `tax` | Income tax | PAYE rows |
| `employee_ni` | Employee National Insurance | NI rows |
| `employer_ni` | Employer National Insurance | NI rows |
| `statutory` | Statutory pay (SSP, SMP, SPP) | Statutory rows |

Each total is compared to the penny (shared money handling, floats refused). A run with a
total missing is refused, not read as zero.
