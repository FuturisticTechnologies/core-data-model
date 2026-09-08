# Month-on-month payroll variance report

Owner: Data Analyst. Ticket SNOV-445. Reference implementation:
`backend/app/core/payroll_variance.py`. The column list is
[`payroll-variance-columns.csv`](./payroll-variance-columns.csv) and a worked
example is [`payroll-variance-example.csv`](./payroll-variance-example.csv).

Payroll approves a run on the strength of its totals, and a total can look
normal while one employee is badly wrong. This report compares every employee's
pay in the run being approved with their own recent pay, so an unusual month is
visible *before* the run is approved rather than after the payslips go out.

It is **read-only**. It reads stored run lines and stored run totals and writes
nothing back.

## 1. Grain and measures

**One row per employee in the current run.** Every employee in the run appears,
whether or not they can be compared (see §4).

Three measures are compared for each employee:

| Measure | Source |
|---|---|
| `gross_pay` | `payroll_run_lines.gross_pay` |
| `total_deductions` | `payroll_run_lines.total_deductions` |
| `net_pay` | `payroll_run_lines.net_pay` |

A line whose own arithmetic fails (`gross_pay - total_deductions != net_pay`) is
refused. The report does not repair a line and then compare it.

## 2. The baseline

The baseline for an employee is the **average of their previous three comparable
runs**.

- A run is *comparable* when it has the **same pay frequency** as the current run
  and its period ended **before** the current run's period end. A weekly run is
  never compared with a monthly one.
- An employee's baseline uses the **latest three comparable runs in which they
  were paid**. A month where they were not in the run (unpaid leave, a gap
  between contracts) is skipped, not counted as zero.
- The average is rounded to the penny, ROUND_HALF_UP, like every other money
  figure in the platform.

## 3. Variance and the flag threshold

For each measure:

- **Variance amount** = current - baseline.
- **Variance percentage** = amount / baseline x 100, to two places. It is empty
  when the baseline is zero, because a percentage of nothing has no meaning.

A measure is **flagged** when the absolute percentage reaches the threshold
(inclusive: exactly 10.00% flags at a 10.00% threshold). Where the baseline is
zero, any non-zero amount is flagged: pay that appears from nothing is exactly
what payroll wants to see.

The threshold is **configurable**. The default is 10.00%. It must be a
non-negative decimal; a float is refused, as it is everywhere money or rates are
handled.

An employee is flagged when any of their three measures is flagged.
