# Pay run NI totals and employer payroll cost

Owner: Data Analyst. Ticket SNOV-384 (milestone M5, delivery reference M5-08).
Field definitions: [`pay-run-ni-totals.csv`](./pay-run-ni-totals.csv). Worked
example: [`pay-run-ni-totals-example.csv`](./pay-run-ni-totals-example.csv).
Pure rules: `backend/app/core/pay_run_ni_totals.py`. Tests:
`backend/tests/test_pay_run_ni_totals.py`.

## 1. Purpose

A payroll admin needs three numbers per run that the run does not show today:
the employee NI total, the employer NI total, and the employer payroll cost. The
employer payroll cost is the figure the client's finance team budgets against.

## 2. The three totals

| Total | Definition |
|---|---|
| `employee_ni_total` | Sum of `employee_ni` across the run's lines |
| `employer_ni_total` | Sum of `employer_ni` across the run's lines |
| `employer_payroll_cost` | `gross_earnings` + `employer_ni_total` |

Employer cost is gross earnings plus employer NI, as the ticket states. It is not
gross plus employee NI, and employee NI is not part of it.

## 3. Tie-out rule

The three totals are stored, so a report reads them directly. The stored values
must tie **exactly** to the line sums, to the penny. The check runs in two places:

- when a run is calculated, before it is saved;
- in the data quality sweep, against stored runs, so a row written badly weeks
  ago is still found.

A mismatch is reported with the check code `PR-NI-01`, the field, the stored
value and the recomputed value. The sweep reports it; the pure function
`tie_out` raises it.

Gross earnings are checked too, because employer cost is built on them. A run
whose gross does not tie fails the same check.

## 4. Rounding

Every amount is held to two decimal places, rounded half up. Money is never a
float. A float input is refused, because a float total can differ from the line
sum by a penny that looks like rounding and is not.

## 5. Reconciliation report

The totals appear in the reconciliation export, alongside the figures already
there. This closes gap 1 in the SNOV-363 specification, where `employer_ni` had no
stored total to tie back to. The export still refuses to write a file when a
stored total disagrees with the lines (SNOV-363 §5).

## 6. Acceptance criteria (from SNOV-384)

| Criterion | How it is met | Test |
|---|---|---|
| Stored totals tie exactly to the line sums | `check_stored_totals` compares each total to the penny | `test_stored_totals_that_tie_pass`, `test_a_one_penny_difference_is_a_mismatch` |
| Reconciliation check added to the data quality suite | Check code `PR-NI-01`; the sweep calls `check_stored_totals` (see §7) | `test_mismatches_carry_the_check_code` |
| Totals appear in the reconciliation report | Named fields on the run; the export reads them (see §5) | `test_the_example_run_ties_out` |

## 7. What is not in this change

The data quality suite and the reconciliation export live in the payroll-engine
repository, next to the pay run tables. They are not in this repository, so this
change does not edit them. It provides:

- the arithmetic and tie-out rule, as pure functions;
- the check code, which the sweep must use;
- the SQL-free definitions in the CSV, which the sweep and report implement.

## 8. Open items

1. **Employer NI per line.** `payroll_run_lines.employer_ni` arrives in M5. Until
   then it is zero on every line, so the employer total and cost equal gross and
   zero employer NI. The check still passes, but it proves nothing about employer
   NI until the per-line figure exists.
2. **Repository.** The ticket names `national-insurance`. The model, migration,
   sweep check and report change belong there. The rules and the example are kept
   here, on `feature/SNOV-384-Pay-run-NI-totals-and-employer-payroll-cost`.
3. **Existing runs.** Runs calculated before the three columns exist have no
   stored totals. Decide whether they are backfilled from their lines or left null
   and excluded from the check.
