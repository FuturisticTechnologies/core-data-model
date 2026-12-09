# Year-end tax and NI reconciliation against run totals

Owner: Data Analyst. Ticket SNOV-459. Reference implementation:
`backend/app/core/year_end_reconciliation.py`. Worked examples:
[`year-end-reconciliation-differences-example.csv`](./year-end-reconciliation-differences-example.csv)
and [`year-end-reconciliation-totals-example.csv`](./year-end-reconciliation-totals-example.csv).

This task is based on the PAYE reference data provenance ([PAYE reference data](./paye-reference-data.md))
and the pay run reconciliation work ([reconciliation export](./reconciliation-export.md),
[pay run NI totals](./pay-run-ni-totals.md)). At year end, the tax and NI each employee
was charged must add up to what the pay runs stored, or the year-end figures reported to
HMRC will not agree with the ledger.

## 1. What it does

1. Sums employee-level tax and NI for each tax year.
2. Reconciles the sums to the pay run totals for the same period.
3. Lists any difference **by employee and by pay run**, with the likely cause.

## 2. Measures

Three amounts, each to the penny (shared money handling, floats refused):

| Measure | Meaning |
|---|---|
| `tax` | Income tax deducted |
| `employee_ni` | Employee National Insurance |
| `employer_ni` | Employer National Insurance |

## 3. Inputs

| Input | Content |
|---|---|
| Pay run totals | Run id, pay date, and the stored tax, employee NI and employer NI |
| Employee run lines | Run id, employee, and that employee's tax, employee NI and employer NI in the run |
| Employee year-end figures (optional) | Tax year, employee, and the year-end tax, employee NI and employer NI as recorded for year-end reporting |

A pay run is in the **tax year its pay date falls in**: 6 April to 5 April. A run paid
on 5 April 2026 is in 2025/26 and one paid on 6 April 2026 is in 2026/27. The tax year
of a line is the tax year of its run.

Inputs are checked first. A pay run listed twice, an employee with two lines in one run,
or lines for a pay run that is not given all stop the report: a stray line is a defect
to look at, not something to skip.

## 4. Reconciliation levels

| Level | Check | Control value | Compared with |
|---|---|---|---|
| Pay run | `YE-RUN-01` | The totals stored on the pay run | The sum of that run's employee lines |
| Employee | `YE-EMP-01` | The employee's year-end figure | The sum of their lines in the tax year |
| Tax year | totals | The pay run totals and year-end totals for the year | The sum of all employee lines in the year |

Differences are control **less** lines: positive means the lines add up to too little.
The tax year totals are shown with the difference at each level alongside, so run-level
differences add up to the tax year's pay run difference (a test checks that).

Without year-end figures only the pay run level is checked, and the year-end totals are
left empty, not zero. An employee with lines but no year-end record is compared with
zero, so they are not missed.

## 5. Causes

Each difference gets the first cause that fits. Causes are only given where the data
shows them; otherwise it is **unexplained**, and a person looks.

### Pay run level

| Order | Cause | Rule |
|---|---|---|
| 1 | No employee lines for the run | The run has a stored total and no lines at all |
| 2 | Rounding | The difference is no more than a penny for each line |
| 3 | An employee line is not in the run total | The lines exceed the total by exactly one line's amount |
| 4 | The run total has no matching employee line | The total exceeds the lines, and nothing explains it |
| 5 | Unexplained | Anything else |

### Employee level

| Order | Cause | Rule |
|---|---|---|
| 1 | An employee line is in another tax year | No lines in this year, and a line in another year equals the difference |
| 2 | No lines for the employee in the tax year | No lines in this year, and no match elsewhere |
| 3 | Rounding | No more than a penny for each line |
| 4 | An employee line is in another tax year | The employee has lines, and a line in another year equals the difference |
| 5 | Unexplained | Anything else |

A line in another tax year is the usual signature of a pay date that sits on the wrong
side of 5 April, or a late payment booked into the next year.

## 6. Worked example

Three runs and three employees. Run `R-2026-03` is paid on 31 March (2025/26), the other
two on 30 April and 29 May (2026/27).

| Where | What the example shows | Cause |
|---|---|---|
| `R-2026-05`, tax | Lines add up to £330.00 against a stored £220.00, so the lines are £110.00 over. £110.00 is exactly E2's line | An employee line is not in the run total |
| `R-2026-05`, employer NI | Stored £165.01 against lines of £165.00 | Rounding |
| E2, 2026/27 tax | Year-end £220.00, lines £210.00 | Unexplained: to be looked at |
| E3, 2026/27 | Year-end shows £50.00 tax, £20.00 NI and £25.00 employer NI; E3 has no lines that year, but has exactly these in the March run | An employee line is in another tax year |

2025/26 reconciles with no differences. For 2026/27 tax the lines add up to £640.00, the
pay runs to £530.00 (difference -£110.00) and the year-end figures to £700.00
(difference +£60.00, which is E2's £10.00 and E3's £50.00).

## 7. Export

Two files in the shared finance CSV format (UTF-8 with a byte-order mark, every field
quoted, LF line endings, money to two places).

**Differences**: `tax_year`, `level`, `check`, `pay_run_id`, `employee_id`, `measure`,
`control_value`, `employee_lines`, `difference` and `cause`. Pay run rows come first,
then employees.

**Totals**: `tax_year`, `measure`, `employee_lines`, `pay_runs`, `pay_run_difference`,
`year_end` and `year_end_difference`.

## 8. Known gaps

1. **The year-end figures are supplied.** The report does not build the year-end (P60)
   figures; it compares them. They need to come from the year-end process.
2. **Employee NI is not split by category.** A mismatch caused by a category change is
   unexplained until the lines carry the category.
3. **Cause rules are heuristics.** A difference of exactly one line's amount is called a
   missing line; a coincidence of equal amounts could be misread. The amounts are shown
   so a person can confirm.
4. **Tax is not split by region or code.** Scottish and Welsh tax are included in `tax`.
5. **Corrections to closed years** (a supplementary run after year end) are shown as
   differences in the year they relate to by pay date, not the year they were made.

## 9. Acceptance

- Employee-level tax and NI are summed for each tax year.
- The totals are reconciled to the pay run totals for the same period.
- Any difference is listed by employee and by pay run, with the cause.
