# Payroll evidence export for reconciliation and audit

Owner: Data Analyst. Ticket SNOV-449 (BRD BR-605, BR-601, OBJ-04). Reference
implementation: `backend/app/core/payroll_evidence_export.py`. The column list is
[`payroll-evidence-export-columns.csv`](./payroll-evidence-export-columns.csv) and a
worked example is [`payroll-evidence-export-example.csv`](./payroll-evidence-export-example.csv).

An employer exports payroll evidence in a form finance and auditors can reconcile
against the general ledger. This page does not restate the reconciliation rules.
It **extends** [the pay run reconciliation export](./reconciliation-export.md)
(SNOV-363), whose grain and control-row rules it follows exactly, and adds the
evidence an auditor asks for next.

## 1. What is inherited, and what is added

| From SNOV-363 (unchanged) | Added here |
|---|---|
| One row per employee per pay run, plus a control row | Tax code, NI category and NI thresholds applied, each with its source |
| Control row = sums of the employee rows next to the stored run totals | Statutory payment and pension columns, empty until M8 and M9 data exists |
| `tie_back` is `PASS` or there is no file | Who produced the export, and when |
| UTF-8 with BOM, every field quoted, money to two places | Tenant scoping, and replacement of an earlier export for the same period |
| The first twenty columns, in order | Columns 21 onwards. Nothing is reordered |

A test compares the first twenty columns of this export with
`reconciliation-export-columns.csv`, so the two cannot drift.

## 2. Grain and the control row

**One row per employee per pay run, plus one control row per pay run.** Employee
rows are ordered by employee number. A period with more than one run (a
supplementary run, for example) exports each run's employee rows followed by that
run's own control row, in pay run id order.

The control row carries, side by side:

- **Sums of the employee rows**: `gross_pay`, `total_deductions`, `net_pay`,
  `employer_ni`, and `employee_count`;
- **Stored totals** from the pay run: `stored_gross_pay`, `stored_total_deductions`,
  `stored_net_pay`, `stored_employer_ni` and `stored_employee_count`.

Employer NI now has a stored total (SNOV-384), so it is tied back like the others.
That closes the first known gap in SNOV-363 section 8. `stored_employer_ni` is
**appended** as column 21 rather than placed beside `employer_ni`, so that columns
1 to 20 stay exactly as specified.

Cells that do not apply to a row type are empty, never `0`, so an empty cell and a
real zero cannot be confused.
