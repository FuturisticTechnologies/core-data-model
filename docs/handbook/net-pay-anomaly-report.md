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

## 5. Report for a run

For each run the report gives:

- the number of employees compared;
- the flagged employees, each with previous net, current net, movement, percentage
  and reason;
- **by reason**, the employee count, the total movement (signed) and the total of the
  absolute movements. Every reason is listed, with zeros where nothing was flagged;
- **all**: the employee count and the total value of the flagged movements.

The signed total can hide large movements that cancel out, which is why the absolute
total is shown as well.

### Tie-out

Every employee's movement, flagged or not, must add up to the change in the run's total
net pay. If it does not, the report is refused (check code `PR-ANOM-01`). A list of
anomalies that does not reconcile to the run cannot be trusted.

### Worked example

Previous run `R-05` (6 May to 5 June 2026): six employees on £2,000.00 each, total
£12,000.00. Current run `R-06` (6 June to 5 July 2026), threshold 10%:

| Employee | Previous | Current | Movement | % | Flagged | Reason |
|---|---|---|---|---|---|---|
| E1 | 2,000.00 | 2,000.00 | 0.00 | 0.00 | no | |
| E2 | 2,000.00 | 2,400.00 | +400.00 | +20.00 | yes | Rate change (from 6 June) |
| E3 | 2,000.00 | 2,100.00 | +100.00 | +5.00 | no | |
| E4 | 2,000.00 | 1,500.00 | -500.00 | -25.00 | yes | Unexplained |
| E5 | 2,000.00 | none | -2,000.00 | -100.00 | yes | Leaver (left 20 June) |
| E6 | 2,000.00 | 1,000.00 | -1,000.00 | -50.00 | yes | Unexplained |
| E7 | none | 1,800.00 | +1,800.00 | none | yes | New starter (from 15 June) |

Flagged: 5 employees, total movement -1,300.00 (absolute 5,700.00). The unflagged
movements add +100.00, and together they make the -1,200.00 change in total net pay
(£12,000.00 to £10,800.00).

## 6. Export

Two files in the shared finance CSV format (UTF-8 with a byte-order mark, every field
quoted, LF line endings, money to two places).

**Detail**, one row per flagged employee, biggest movement first within a run:
`run_id`, `previous_run_id`, `employee_id`, `previous_net_pay`, `net_pay`, `movement`,
`movement_percent` and `reason`.

**Summary**, per run a row for each reason and then an `all` row: `run_id`,
`previous_run_id`, `reason`, `employees`, `total_movement` and `total_absolute_movement`.

## 7. Known gaps

1. **Facts are supplied, not read.** The start date, leaving date and rate change date
   come from the employee and contract records. Until those are joined in, every
   movement is unexplained.
2. **Net pay only.** Gross, deductions and employer cost are covered by the
   [payroll variance report](./payroll-variance-report.md).
3. **Only the latest rate change** is considered. An employee with two changes in
   one period is explained by either.
4. **Statutory pay and one-off payments** (a bonus, back pay, a statutory payment)
   move net pay without a rate change, and are unexplained here. A fifth reason for them
   is a sensible next step once the data is available.
5. **No reason for the threshold.** The 10% default is a starting point to agree with
   payroll, not a rule.

## 8. Acceptance

- Employees whose net pay moves by more than the agreed threshold from the previous run
  are flagged.
- Flags are grouped by new starter, leaver, rate change or unexplained.
- Each run shows the employee count and total value of its flagged movements.
