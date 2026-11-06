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

## 3. Evidence columns

Each employee row says which tax code, NI category and NI thresholds were applied
and **where each came from**. The point is that a figure can be traced to the
reason it was used.

| Columns | Content | Source vocabulary |
|---|---|---|
| `tax_code`, `tax_code_source`, `tax_code_source_reference` | The tax code applied, upper-cased, and checked against the tax code pattern | `P45`, `P6_P9_NOTICE` or `MANUAL`, as in [tax code history](./tax-code-history.md). The reference (a notice reference, say) is optional |
| `ni_category`, `ni_category_source` | The NI category letter, checked against the catalogue ([NI categories](./ni-category-catalog.md)) | Free text, required. The example uses `EMPLOYEE_RECORD` |
| `ni_primary_threshold`, `ni_secondary_threshold`, `ni_upper_earnings_limit`, `ni_thresholds_source` | The thresholds applied for the pay period, each positive | A reference data code, for example `NI_2026_27`; see [NI reference data](./ni-reference-data.md) |

A line missing any of these is refused. An export with a blank source is evidence
of nothing.

A test checks that the thresholds in the worked example equal the reference data
in force on the payment date, so an example cannot quote figures the platform
would not have used.

## 4. Statutory payment and pension columns

`statutory_pay`, `employee_pension` and `employer_pension` are included from the
start and stay **empty** until M8 and M9 data is available.

For one pay run they are **all or nothing**:

- given for every employee: the cells are filled and the control row sums them;
- given for none: every cell, control row included, is empty;
- given for some employees and not others: the export is **refused**.

The last case is refused because the control row's sum would add only the
employees who had a figure, and look like a total. A control sum that quietly
covers part of the workforce is the failure this export exists to prevent.

These columns have no stored pay run total to tie to yet, so they are summed on
the control row but not tied back (section 9).

## 5. The export fails rather than emitting a file

If any pair on a control row disagrees, **no file is produced**, and no export
record is made. The caller receives one error (check code `EVD-01`) naming every
disagreeing column and both values, so the cause is found in one pass:

```
EVD-01 run R-1: gross_pay 4300.00 vs stored_gross_pay 4300.01; employee_count 2 vs stored_employee_count 3
```

Pairs checked: gross pay, total deductions, net pay, employer NI, and employee
count. A line whose own arithmetic fails (`gross - deductions != net`) is refused
before it can reach a control row.

If one run in a multi-run period fails, the **whole** export fails. A partial file
for a period would be reconciled as if it were complete.

## 6. Tenant scope, who and when

- **Tenant-scoped.** The export is built for one employer. A run that belongs to
  another employer stops it, as does a run that does not cover the export period.
- **Who and when.** `produced_by` and `produced_at` are on **every row**, so a file
  that has been detached from the system still says who made it and when.
  `produced_at` is a timezone-aware time, written in UTC as `YYYY-MM-DDTHH:MM:SSZ`.
- **Export record.** Alongside the file the export returns an audit record: export
  id, tenant, period, the pay runs included, who, when, the row count, and the
  SHA-256 of the file. The hash lets anyone confirm a file is the one that was
  produced and has not been edited since.

## 7. A re-run replaces the earlier export

An export is identified by **tenant and period**. Running it again for the same
tenant and period **replaces** the earlier export; it never adds a second one.

- The new record's `supersedes` names the export it replaced.
- Another period's export, and another tenant's export for the same dates, are
  left exactly as they were.
- A registry that already holds two exports for one tenant and period is corrupt,
  and is refused rather than quietly repaired.

Replacement is deliberate, not cosmetic. Two exports for one period would let
finance reconcile against the older one without knowing.

## 8. Formatting

As the shared finance formatting (`app/core/report_export.py`) and SNOV-363
section 6: UTF-8 **with a byte-order mark**, comma delimiter, every field quoted,
LF line terminator, money to two decimal places with no thousands separator, dates
as ISO 8601, and an empty string for a cell that does not apply.

## 9. Known gaps

1. **Statutory and pension columns are not tied back.** The pay run stores no
   statutory or pension total in this export's scope. When M8 and M9 store them,
   they should join the pairs in section 5. (The pension totals named in the
   [pension reconciliation](./pension-reconciliation-report.md) are the candidates.)
2. **NI category and threshold sources are free text.** Only the tax code source
   has an agreed vocabulary. Agree one for the other two before finance filters on them.
3. **Storing the file and the record is not part of this module.** It builds both;
   where they are kept, and who may download them, belongs to the API.
4. **One threshold set per line.** The thresholds are repeated on every employee
   row for readability, although they are the same for every employee in a run.
5. **Carried over from SNOV-363 section 8:** the reference implementation in
   `payroll-engine` emits a different shape (one row per metric, with variance
   columns), and LF against CRLF is still to be confirmed with finance.

## 10. Acceptance

- If the control row's two totals disagree, the export fails rather than emitting a file.
- The export is tenant-scoped and records who produced it and when.
- A re-run for the same period replaces the earlier export instead of adding to it.
- The file opens in Excel with no character corruption (the BOM is present).
