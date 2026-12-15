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
