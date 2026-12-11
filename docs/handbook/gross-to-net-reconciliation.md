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
