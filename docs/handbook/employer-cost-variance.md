# Employer NI and pension cost variance report by month

Owner: Data Analyst. Ticket SNOV-509. Reference implementation:
`backend/app/core/employer_cost_variance.py`. The worked example is
[`employer-cost-variance-example.csv`](./employer-cost-variance-example.csv).

This task is based on the pay run NI totals ([pay run NI totals](./pay-run-ni-totals.md)),
the [pension reconciliation](./pension-reconciliation-report.md) and the earlier month-on-month
[payroll variance](./payroll-variance-report.md) work. Finance wants to know why the employer's
National Insurance and pension cost moved from one month to the next, and from the same
month a year ago, before it shows up in the ledger.

## 1. What it does

1. Compares the employer NI and employer pension cost for each month with the previous
   month and with the same month last year.
2. Explains movements above an agreed threshold: headcount, rate change, starters and
   leavers.
3. Presents the results by employer and by NI category.

## 2. Inputs

One line for each employer, NI category and month:

| Input | Meaning |
|---|---|
| Employer, month, NI category | What the line is for. A date in the month is read as that month |
| Headcount | Employees paid in the month in that category |
| Starters, leavers | Employees who joined or left in the month |
| Employer NI, employer pension | The cost for the month, to the penny (floats refused, never negative) |

Two lines for one employer, category and month stop the report. Rate changes are passed in
as the dates a rate took effect for each cost.

## 3. Movements and the threshold

A cost is compared in two ways: **previous month** and **same month last year**. The
movement is `current - baseline`, and its percentage is that difference over the baseline,
to two places.

- A movement is **flagged** when its percentage, up or down, is **at or above** the
  threshold. A movement exactly at the threshold is flagged.
- The agreed threshold is a **parameter** of the report. The default is 10%, and a
  different figure can be passed in. It must be a percentage above zero, not a float.
- If there is no line for the baseline month, or its cost is nil, the movement is
  **not comparable**. It is shown with an empty percentage, never as a percentage of
  nothing.
- A month with no line for an employer and category counts as nil, so a category that
  stopped shows as a fall to zero and is not dropped.

## 4. Causes

A flagged movement gets every cause the figures show, in this order. A cause is given only
where the data shows it.

| Cause | When |
|---|---|
| `rate_change` | A rate for that cost took effect after the baseline month ended and by the end of the current month |
| `headcount_change` | Headcount moved in the **same direction** as the cost |
| `starters` | The cost went up, the comparison is with the previous month, and the month had starters |
| `leavers` | The cost went down, the comparison is with the previous month, and the month had leavers |
| `unexplained` | None of the above. A person looks |

Starters and leavers are the month's own movement, so they explain a change since last
month and not a change since last year. A year-on-year movement is explained by headcount
and rate change only.

## 5. By employer and NI category

Each employer is reported **across all NI categories** (`ALL`) first, then for each NI
category. Pension cost has no category of its own, so it follows the category of the
employee it is paid for. The total is the sum of the categories, and its causes use the
total headcount, starters and leavers.

## 6. Worked example

Two employers, June 2026 compared with May 2026 and June 2025, and a rate change on
6 April 2026 for employer NI.

| Employer and category | Cost | Comparison | Movement | Causes |
|---|---|---|---|---|
| `EMP-1`, A | Employer NI | Previous month | £10,000.00 to £11,000.00, +10.00% | Headcount change, starters |
| `EMP-1`, M | Employer NI | Previous month | £2,000.00 to £1,500.00, -25.00% | Headcount change, leavers |
| `EMP-1`, M | Employer NI | Same month last year | No line a year ago | Not comparable |
| `EMP-1`, all categories | Employer NI | Same month last year | £10,800.00 to £12,500.00, +15.74% | Rate change, headcount change |
| `EMP-1`, all categories | Employer pension | Same month last year | £3,900.00 to £4,700.00, +20.51% | Headcount change |
| `EMP-2`, A | Employer pension | Same month last year | £500.00 to £400.00, -20.00% | Unexplained |

Seven movements are flagged, and two of them (the pension of `EMP-2` in category A and in
total) are unexplained.

## 7. Export

`report_csv` writes the shared finance CSV (UTF-8 with a byte-order mark, every field
quoted, LF line endings, money to two places), one row for each employer, category, cost
and comparison. `flagged_only` gives just the flagged movements.

| Column | Meaning |
|---|---|
| `month`, `baseline_month` | The month and the month it is compared with, as `YYYY-MM` |
| `employer_id`, `ni_category` | The employer and the NI category, or `ALL` |
| `measure`, `comparison` | `employer_ni` or `employer_pension`; `previous_month` or `same_month_last_year` |
| `current`, `baseline`, `difference`, `percent` | The figures. Baseline, difference and percent are empty when not comparable |
| `status` | `flagged`, `within_threshold` or `not_comparable` |
| `causes` | The causes, separated by `;`. Empty unless flagged |

## 8. Known gaps

1. **The threshold is not yet agreed.** The report takes it as a parameter. The 10% default
   is a placeholder until the finance owner confirms the figure.
2. **Rate changes are supplied.** The report does not read them from the reference data; the
   caller passes the effective dates.
3. **Causes are not sized.** When headcount and a rate change are both named, the report does
   not say how much of the movement each accounts for.
4. **Starters and leavers are counts for the month.** A part-month starter or leaver is one
   person, whatever the days worked.
5. **Employer pension is by NI category.** If pension is held at another level, the split by
   category would need to be derived.

## 9. Acceptance

- Employer NI and employer pension cost is compared for each month with the previous month
  and the same month last year.
- Movements above the threshold are explained by headcount, rate change, starters and
  leavers, or marked unexplained.
- The results are presented by employer and by NI category.
