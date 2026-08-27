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

## 3. The sample

The sample is **repeatable**: runs are ordered by pay date then id and picked at even
steps, always including the first and the last. The same runs are checked each time, and
the sample covers the whole period instead of only the latest runs. A sample larger than
the number of runs is every run. A run listed twice stops the check.

The size is a parameter. A change to one dataset needs only the runs that dataset can
reach, so the caller chooses the runs and the size.

## 4. Which reference rows can cause a difference

The rows come from the [change log](./reference-data-change-log.md). Only rows that are
**introduced** or **changed** can move a total. A rollover into a new period with the same
value cannot, and is left out.

A difference is explained by a row that:

1. Can move that total (the dataset table above, or a code the caller narrows), and
2. Was **in force on the run's pay date**: it starts on or before the pay date and has not
   ended before it. A row that starts on the pay date is in force that day.
