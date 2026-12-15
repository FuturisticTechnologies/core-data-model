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
