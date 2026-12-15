# Gross-to-net reconciliation by pay frequency

Owner: Data Analyst. Ticket SNOV-508. Reference implementation:
`backend/app/core/gross_to_net_reconciliation.py`. Worked examples:
[`gross-to-net-exceptions-example.csv`](./gross-to-net-exceptions-example.csv),
[`gross-to-net-runs-example.csv`](./gross-to-net-runs-example.csv) and
[`gross-to-net-frequencies-example.csv`](./gross-to-net-frequencies-example.csv).

This task is based on the pay run reconciliation work ([reconciliation export](./reconciliation-export.md),
[pay run NI totals](./pay-run-ni-totals.md)) and the [synthetic payroll dataset](./synthetic-payroll-dataset.md).
Each payslip states a gross pay, the deductions taken and a net pay. If those do not agree,
the employee has been paid the wrong amount or the stored figures cannot be trusted.

## 1. What it does

1. For each pay frequency (weekly, fortnightly, four-weekly and monthly), reconciles gross
   pay to net pay through tax, NI, pension and other deductions.
2. Reports any payslip where the components do not add up to net pay, with the cause.
3. Summarises totals and exceptions per pay run.

## 2. The rule

For every payslip:

```
expected net = gross pay - tax - employee NI - employee pension - other deductions
difference   = stored net pay - expected net
```

A payslip is **OK** when the difference is exactly zero. The comparison is to the penny
(shared money handling, floats refused). Employer NI and employer pension are not part of
it: they are costs to the employer and are not taken from the employee's pay.

Amounts must not be negative. The pay frequency must be one of the four configured
frequencies; `four-weekly` and `four_weekly` are the same.

## 3. Causes

Each payslip that does not add up gets the **first** cause that fits. A cause is given only
where the figures show it; otherwise the payslip is **unexplained** and a person looks.

| Order | Cause | Rule |
|---|---|---|
| 1 | `rounding` | The difference is a penny either way |
| 2 | `<deduction>_not_deducted` | Net pay is higher than expected by exactly one deduction, so that deduction was not taken off. The deductions are tested in the order tax, employee NI, employee pension, other deductions |
| 3 | `<deduction>_deducted_twice` | Net pay is lower than expected by exactly one deduction |
| 4 | `net_pay_above_gross_pay` | Nothing above fits and net pay is more than gross pay |
| 5 | `unexplained` | Anything else |

A deduction of nothing is skipped, because it cannot explain a difference. When two
deductions have the same amount the first in the order above is named, and the amounts are
in the export so a person can confirm.

## 4. Summaries

**Per pay run**: payslips, gross pay, each deduction, net pay, the net pay the components
give, the difference and the number of exceptions. A run has one pay frequency; a run that
mixes frequencies, an employee with two payslips in one run, or a payslip listed twice
stops the check, because each is a defect to look at and not a row to skip.

**Per pay frequency**: runs, payslips, exceptions, gross pay, net pay, expected net and the
difference. All four frequencies are always shown, including any with no pay runs, so a
missing frequency is visible rather than silent.

The totals for the runs add up to the totals for their frequency (a test checks that).

## 5. Worked example

Ten payslips in four pay runs, one for each frequency.

| Payslip | Frequency | What it shows | Cause |
|---|---|---|---|
| `W-1`, `W-2` | Weekly | Add up | |
| `F-1` | Fortnightly | Adds up | |
| `F-2` | Fortnightly | Net pay £714.01 against £714.00 | Rounding |
| `4-1`, `4-2` | Four-weekly | Add up | |
| `M-1` | Monthly | Net pay £25.00 too high; the £25.00 other deduction was not taken off | Other deductions not deducted |
| `M-2` | Monthly | Adds up | |
| `M-3` | Monthly | Net pay £3,500.00 on gross pay of £2,200.00 | Net pay above gross pay |
| `M-4` | Monthly | Net pay £80.00 too low; the £80.00 pension was taken twice | Employee pension deducted twice |

Four of the ten payslips are exceptions: one in the fortnightly run and three in the monthly run.

## 6. Export

Three files in the shared finance CSV format (UTF-8 with a byte-order mark, every field
quoted, LF line endings, money to two places).

| File | One row per | Columns |
|---|---|---|
| Exceptions | Payslip that does not add up, by run then employee. Header only when all do | `pay_run_id`, `frequency`, `employee_id`, `payslip_id`, the amounts, `expected_net`, `difference`, `cause` |
| Runs | Pay run, ordered by frequency then run | `pay_run_id`, `frequency`, `payslips`, the totals, `expected_net`, `difference`, `exceptions` |
| Frequencies | Pay frequency, all four | `frequency`, `runs`, `payslips`, `exceptions`, `gross_pay`, `net_pay`, `expected_net`, `difference` |

## 7. Known gaps

1. **Only the payslip is checked.** The check does not recompute tax, NI or pension from
   the rates. It shows that the stored figures agree with each other, not that each figure
   is right. The tax and NI checks are separate tasks.
2. **Employer-side costs are out of scope.** Employer NI and employer pension do not reduce
   net pay.
3. **Cause rules are heuristics.** A difference equal to one deduction is read as that
   deduction being missed or taken twice, and a coincidence of equal amounts could be
   misread.
4. **Statutory pay and benefits are inside gross.** Statutory pay is part of gross pay here,
   and benefits in kind and attachments of earnings come through as other deductions.
   They are not split out.
5. **Negative payslips are refused.** A reversal or a correction with a negative amount
   stops the check until it is decided how they should be shown.

## 8. Acceptance

- For each pay frequency, gross pay is reconciled to net pay through tax, NI, pension and
  other deductions.
- Any payslip where the components do not add up to net pay is reported with the cause.
- Totals and exceptions are summarised per pay run.
