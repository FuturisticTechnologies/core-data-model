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

## 4. Employees who are not comparable

An employee with **fewer than three prior comparable runs** is shown with status
`not_comparable`. They are not excluded silently:

- their current gross, deductions and net are shown;
- baseline, variance amount and variance percentage are empty, and are never
  filled with zero, so an empty cell cannot be mistaken for "no movement";
- `reason` says how many prior runs were found, for example
  `2 prior comparable run(s); 3 needed`;
- they are never flagged, because there is nothing to flag against, and they
  still count in the run totals (§6).

New starters are the usual case, but not the only one: an employee who has
returned after a long gap, or who moved pay frequency, falls here too.

## 5. Likely causes

Where the inputs show a reason for a movement, the row names it in `causes`
(several are joined with `;`, in this fixed order):

| Cause | Shown when |
|---|---|
| `statutory_payment` | Statutory pay (SSP, SMP, SPP) is paid in the current run and was in none of the baseline runs, or the reverse |
| `tax_code_change` | The current tax code differs from the one on the employee's most recent baseline run |
| `new_starter` | The employee is marked as a starter in the current run |

A cause is *where known*. A flagged row with an empty `causes` cell is a
movement nobody has explained yet; the report does not guess. A continuing
statutory payment is not a cause: it is already in the baseline.

Causes are shown for every row, flagged or not, and for not-comparable rows too.

## 6. Tie-out to the stored run totals

The report refuses to build unless the current run's line totals equal the stored
pay run totals, to the penny:

| Line total | Stored on the pay run |
|---|---|
| `gross_pay` | `pay_runs.gross_earnings` |
| `total_deductions` | `pay_runs.total_deductions` |
| `net_pay` | `pay_runs.net_pay` |

A disagreement raises `VarianceTieOutError` naming each column and both values,
with check code `PR-VAR-01`. A variance report built on lines that do not add to
the run would send payroll looking for movements that are really a defect.

The run totals include the not-comparable employees. For every measure:

> comparable current + not-comparable current = run total = stored total

so the variance shown for the comparable employees can always be traced back to
the stored figure.

## 7. Export

The export is a CSV for the client's finance team, and follows the formatting
rules of the [pay run reconciliation export](./reconciliation-export.md) §6.

| Rule | Value |
|---|---|
| Encoding | UTF-8 **with a byte-order mark**, so it opens correctly in Excel |
| Quoting | Every field quoted |
| Money and percentages | Two decimal places, no thousands separator, no symbol |
| Empty cells | Empty string, never `0`; an empty cell means "does not apply" |
| Line terminator | LF |

Rows, in order:

1. `employee` - one per employee, ordered by employee number;
2. `comparable_total` - current, baseline and variance for the comparable
   employees only;
3. `total` - the current figures for the whole run, equal to the stored totals.

The `total` row carries no baseline or variance: across a mix of comparable and
not-comparable employees there is no single baseline to compare with.

## 8. Known gaps

1. **Pay frequency is the only comparability test.** Two monthly runs are
   comparable even if one is a bonus run. Tagging run types is a follow-up.
2. **Statutory pay is passed in, not read.** The report takes each line's
   statutory pay as an input. Until the M8 payment tables exist as models, the
   caller supplies it from the statutory payment records.
3. **The starter flag is passed in.** It is derived by the caller from the
   employment start date against the pay period; the report does not read
   `employees`.
4. **No cost-centre cut.** The ticket does not ask for one; SNOV-448 covers
   cost-centre filtering for the dashboard.

## 9. Acceptance

- Variance totals tie back to the stored pay run totals, and a run that does not
  tie produces no report.
- An employee with fewer than three prior runs appears as `not_comparable`.
- The export opens in Excel with no character corruption.
