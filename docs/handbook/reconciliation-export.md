# Pay run reconciliation export

Owner: Data Analyst. Ticket SNOV-363 (milestone M3, delivery reference M3-14).
This is the specification the finance reconciliation file must follow. The
machine-readable column list is [`reconciliation-export-columns.csv`](./reconciliation-export-columns.csv),
and a worked example is [`reconciliation-export-example.csv`](./reconciliation-export-example.csv).

Finance reconciles against the general ledger at month end, in a spreadsheet.
Until now each request produced a slightly different CSV. This spec fixes the
shape, so the file is the same every time for the same pay run.

## 1. Grain

**One row per employee per pay run, plus one control row.**

Not one row per line item. A line item is an adjustment that someone keyed, and
the number of them varies by month. If the row count followed the line items,
the subtotal finance checks would move without any change in pay. Line items
feed the employee row's totals; they do not appear as rows of their own.

The control row is the last row of the file. It is the only row that carries
the reconciliation totals (see §4).

## 2. Columns

Every row has the same 20 columns in this order. Cells that do not apply to a
row type are left empty, never filled with zero, so an empty cell and a real
zero cannot be confused.

| # | Column | Employee row | Control row | Source |
|---|---|---|---|---|
| 1 | `row_type` | `employee` | `control` | Constant |
| 2 | `pay_run_id` | Yes | Yes | `pay_runs.id` |
| 3 | `period_start` | Yes | Yes | `pay_periods.period_start`, ISO 8601 |
| 4 | `period_end` | Yes | Yes | `pay_periods.period_end`, ISO 8601 |
| 5 | `payment_date` | Yes | Yes | `pay_periods.payment_date`, ISO 8601 |
| 6 | `employee_number` | Yes | Empty | `payroll_run_lines.employee_number` |
| 7 | `employee_name` | Yes | Empty | `payroll_run_lines.employee_name` |
| 8 | `gross_pay` | Yes | Sum of employee rows | `payroll_run_lines.gross_pay` |
| 9 | `total_deductions` | Yes | Sum of employee rows | `payroll_run_lines.total_deductions` |
| 10 | `net_pay` | Yes | Sum of employee rows | `payroll_run_lines.net_pay` |
| 11 | `employer_ni` | Yes | Sum of employee rows | `payroll_run_lines.employer_ni` (arrives in M5, see §8) |
| 12 | `employee_count` | Empty | Count of employee rows | Derived |
| 13 | `stored_gross_pay` | Empty | Stored total | `pay_runs.gross_earnings` |
| 14 | `stored_total_deductions` | Empty | Stored total | `pay_runs.total_deductions` |
| 15 | `stored_net_pay` | Empty | Stored total | `pay_runs.net_pay` |
| 16 | `stored_employee_count` | Empty | Stored count | `pay_runs.employee_count` |
| 17 | `tie_back` | Empty | `PASS` | Derived; the export does not write any other value |
| 18 | `currency` | Yes | Yes | `payroll_run_lines.currency` |
| 19 | `calculation_version` | Yes | Yes | `pay_runs.calculation_version` |
| 20 | `ledger_entry_hash` | Yes | Yes | `pay_runs.ledger_entry_hash` |

Column 11 sits after `net_pay` and before `employee_count`, on purpose. It is
employer cost, not a deduction. Placing it among the deduction columns is the
most common way these files are misread.

## 3. Employee rows

- One row for every `payroll_run_lines` row of the pay run, ordered by
  `employee_number`.
- Each amount is the line's own stored figure. The export does not recalculate.
- `gross_pay`, `total_deductions` and `net_pay` are taken from the line as stored.
  The line's arithmetic (`gross_pay - total_deductions = net_pay`) is checked
  before export, and a line that fails it stops the export (§5).

## 4. Control row

The control row is where the two independent sources meet.

- **Sums of the employee rows** (columns 8 to 11) are computed from the lines.
- **Stored totals** (columns 13 to 16) are the figures held on the pay run.

These come from different code paths in the engine: one from the lines, one
from the run. A disagreement between them is a real defect, not a rounding
matter, and the export treats it that way. `tie_back` is `PASS` only when every
pair agrees to the penny.

Pairs checked:

| Sum (control row) | Stored (control row) |
|---|---|
| `gross_pay` | `stored_gross_pay` |
| `total_deductions` | `stored_total_deductions` |
| `net_pay` | `stored_net_pay` |
| `employee_count` | `stored_employee_count` |

## 5. The export fails rather than emitting a file

If any pair in §4 disagrees, **no file is produced**. The caller receives an
error that names each disagreeing column and both values.

The reasoning, from the ticket: a reconciliation document that is internally
inconsistent is worse than no document. Someone reconciles against it, and the
discrepancy is attributed to the general ledger. Emitting the file with a
warning is not an acceptable option.

The same rule applies to a line whose own arithmetic fails (`gross_pay -
total_deductions != net_pay`).

## 6. Formatting

| Rule | Value |
|---|---|
| Encoding | UTF-8 **with a byte-order mark**, because finance opens these in Excel |
| Delimiter | Comma |
| Quoting | Every field quoted, so spreadsheets do not reinterpret codes and hashes |
| Header | First line, column names exactly as §2 |
| Money | Two decimal places, ROUND_HALF_UP, no thousands separator, no currency symbol, never scientific notation |
| Dates | ISO 8601 `YYYY-MM-DD` |
| Empty cells | Empty string, never `0` or `NULL` |
| Line terminator | LF, as produced by the reference writer. **To confirm with finance** whether Excel on their machines needs CRLF |

Money is always constructed from text or `Decimal`, never from a float.

## 7. Integrity tie-back

`ledger_entry_hash` is on every row, so a spreadsheet can be checked back
against the immutable record. The hash is the head of the pay run's ledger
chain, and `ledger_verify` recomputes the chain from the stored rows.

Without the hash the export is a claim. With it, the export is evidence: a row
edited after download cannot be matched to the chain.

The hash is the same on every row of one pay run, by design. It identifies the
run, not the row.

## 8. Known gaps

These are recorded so nobody reads the spec as already true.

1. **`employer_ni` has no stored total yet.** `pay_runs` does not hold an
   employer NI total, so column 11 cannot be tied back. It is covered by the sum
   check only until M5 adds the stored figure. Until then it is `0.00` on every
   line.
2. **The reference implementation emits a different shape.** The reconciliation
   module in `payroll-engine` (SNOV-357, `app/core/reconciliation.py`) writes one
   row per metric, with variance columns, and no employee rows. This spec
   requires employee rows and the control row. The two need reconciling before
   the export is switched on for finance.
3. **Variance columns are not in this spec.** The reference module adds
   `previous`, `movement`, `movement_pct` and `over_threshold`. The ticket does
   not ask for them. Decide whether they stay in the finance file or move to a
   separate report.
4. **Repository.** The ticket names `payroll-engine`. This spec is kept here, in
   `docs/handbook/`, so it sits with the other reference documents. Confirm that
   this is the intended home.

## 9. Acceptance

The export is accepted when:

- the header and column order match §2 and the columns file;
- an employee row exists for every line of the run, and no line-item rows appear;
- the control row's sums match the employee rows, and its stored columns match
  the pay run, to the penny;
- a run that does not tie back produces no file and an error;
- the file opens in Excel with no character corruption (the BOM is present);
- every row carries the same `ledger_entry_hash`, and it verifies with `ledger_verify`.
