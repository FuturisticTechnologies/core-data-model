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

## 5. Causes

| Cause | Meaning | Defect? |
|---|---|---|
| `reference_change` | One or more changed rows were in force on the pay date, so the difference is expected. The rows are named | No |
| `run_before_the_change` | The only rows that could move this total start **after** the pay date, so they cannot explain it | **Yes** |
| `no_reference_change_in_force` | No row could move this total | **Yes** |

When several rows could have moved the same total, all are named. The report does not say
which of them contributed how much, so a person decides from the rates.

A defect is a run that moved without a reference reason. It usually means a rule that was
changed in code, a run that read the wrong tax year's rows, or a stored total that was
wrong to begin with.

## 6. Worked example

The example puts three changes under test: the NI weekly Secondary Threshold for 2026/27,
the SSP weekly rate (£118.75 to £123.25) and the SMP flat rate (£187.18 to £194.32). The
three closed runs are re-run, and the figures from the re-run are illustrative.

| Run | Pay date | Total | Stored | Re-run | Cause |
|---|---|---|---|---|---|
| `R-2026-03` | 31 Mar 2026 | Employer NI | 410.00 | 412.50 | Run before the change (defect): the NI rows start 6 April |
| `R-2026-04` | 30 Apr 2026 | Employer NI | 415.00 | 405.40 | Reference change: NI Secondary Threshold weekly |
| `R-2026-04` | 30 Apr 2026 | Statutory | 118.75 | 123.25 | Reference change: the statutory rows |
| `R-2026-05` | 29 May 2026 | Gross | 25,000.00 | 25,010.00 | No reference change in force (defect) |
| `R-2026-05` | 29 May 2026 | Statutory | 187.18 | 194.32 | Reference change: the statutory rows |

Three of the five differences are expected. The other two are defects. The statutory rows
name both the SSP and SMP rates, because either could have moved a statutory total.

## 7. Export

`regression_csv` writes the shared finance CSV (UTF-8 with a byte-order mark, every field
quoted, LF line endings, money to two places), one row per total that moved, ordered by
run then measure. A check where every run matched gives the header only.

| Column | Meaning |
|---|---|
| `run_id`, `pay_date`, `measure` | The run and the total |
| `stored`, `rerun`, `difference` | The stored total, the re-run total, and re-run less stored |
| `cause` | One of the causes in section 5 |
| `reference_rows` | The rows named, as `dataset code qualifier from date`, separated by `;`. Empty for a defect |

## 8. Known gaps

1. **The re-run is supplied.** This check compares totals and attributes differences. It
   does not calculate pay: the caller supplies a function that re-runs a closed run on the
   current reference data.
2. **Rows are attributed, not proven.** A difference is matched to the rows that could have
   caused it. It is not traced through the calculation.
3. **Several rows give several names.** When more than one row could have moved a total, all
   are named and a person decides.
4. **Dataset to measure mapping is coarse.** All PAYE rows are treated as able to move tax,
   and so on. The caller can narrow it by code.
5. **A difference that cancels out is missed.** If one change adds £5.00 to a total and
   another takes £5.00 off, the total matches and nothing is reported.
6. **The sample can miss a run.** A small sample may not include the one run a change
   affects. A larger sample is cheaper than an unnoticed difference.

## 9. Acceptance

- A sample of closed pay runs is re-run after each reference data change.
- Gross, tax, NI and statutory totals are compared with the stored results.
- Any difference is recorded with the reference row that caused it.
