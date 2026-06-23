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

## 3. Movement

For each employee in **either** run, the movement is this run's net pay less last
run's. Someone missing from a run has a net pay of zero in it, so a leaver shows as a
fall of their whole net pay and a new starter as a rise of their whole net pay.

The percentage is the movement over last run's net pay, to two places, half up. It is
empty (not zero) for someone who was not in the previous run.

Runs are compared in period order, each against the one before it. The first run has
nothing to compare with and has no report. Runs whose periods overlap are refused,
because "the previous run" would be ambiguous.

## 4. Reasons

Each flagged movement gets the first reason that applies, in this order.

| Reason | Rule |
|---|---|
| New starter | Not paid in the previous run, paid in this one, and the start date falls in this run's period |
| Leaver | The leaving date falls in this run's period (the final pay may be nil, smaller or larger) |
| Rate change | Paid in both runs, and the date of the pay rate change falls in this run's period |
| Unexplained | None of the above |

"In this run's period" means **after the previous run's period ended and on or before
this one ends**. A date outside that window does not explain the movement. In
particular a starter who should have been paid a run ago, or someone still paid after
their leaving date, is left **unexplained** for a person to look at; the report does
not guess.

Someone who is a leaver and also had a rate change is reported as a leaver, as that is
the stronger explanation. The facts come from the employee record: start date, leaving
date and the effective date of the latest pay rate change. They are supplied by the
caller; this report does not look them up.
