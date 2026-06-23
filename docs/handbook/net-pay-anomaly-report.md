# Pay run anomaly report for net pay movement

Owner: Data Analyst. Ticket SNOV-458. Reference implementation:
`backend/app/core/net_pay_anomaly.py`. Worked examples:
[`net-pay-anomaly-example.csv`](./net-pay-anomaly-example.csv) (flagged employees) and
[`net-pay-anomaly-summary-example.csv`](./net-pay-anomaly-summary-example.csv) (by reason).

This report is based on the pay run NI totals ([pay run NI totals](./pay-run-ni-totals.md))
and the month-on-month variance ([payroll variance report](./payroll-variance-report.md))
work. The variance report compares an employee with an average of recent runs across
gross, deductions and net. This one is narrower and simpler: **net pay against the
previous pay run**, grouped by why it moved, so a payroll admin can clear the
explained movements quickly and look at the rest.

## 1. What it does

1. Flags employees whose net pay moves by more than an agreed threshold from the
   previous pay run.
2. Gives each flag one reason: **new starter**, **leaver**, **rate change** or
   **unexplained**.
3. States, for each run, the number of employees flagged and the total value of the
   flagged movements.

## 2. The threshold

The threshold is agreed with payroll and is configurable. It has two limits and a
movement must be bigger than **both**:

| Limit | Default | Meaning |
|---|---|---|
| `percent` | 10.00 | Share of last run's net pay |
| `minimum_amount` | 0.00 | Floor in pounds, so a large percentage on a small payment can be ignored |

Both are strict: a movement of exactly 10.00% is **not** flagged. An employee with no
net pay in the previous run has no percentage, so only the minimum amount applies to
them. Floats and negative limits are refused.
