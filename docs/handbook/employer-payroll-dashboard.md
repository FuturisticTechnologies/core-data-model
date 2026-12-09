# Employer payroll summary, liabilities and year-to-date dashboard

Owner: Data Analyst. Ticket SNOV-448 (BRD BR-904, BR-205, AC-15; phase 10).
Reference implementation: `backend/app/core/employer_payroll_dashboard.py`. The
column list is [`employer-payroll-dashboard-columns.csv`](./employer-payroll-dashboard-columns.csv)
and a worked example is [`employer-payroll-dashboard-example.csv`](./employer-payroll-dashboard-example.csv).

> As an employer, I need payroll summaries, liabilities and year-to-date
> positions across my workforce so I can review the wage bill and what is owed to
> HMRC without exporting raw data.

This page defines the numbers behind that view and the rules that keep them
trustworthy. It is **read-only**: it reads stored pay run lines and stored run
totals, and writes nothing back.

## 1. Who sees what

One employer at a time. A user of one employer sees only that employer's
figures; see §6 for how that is enforced.

## 2. Measures

Five figures are stored on every run and every line. The rest are derived from
them, never stored separately, so they cannot drift.

| Measure | Definition | Source |
|---|---|---|
| Gross pay | Stored | `payroll_run_lines.gross_pay` |
| Income tax | Stored | `payroll_run_lines.income_tax` |
| Employee NI | Stored | `payroll_run_lines.employee_ni` |
| Employer NI | Stored | `payroll_run_lines.employer_ni` |
| Net pay | Stored. Gross less income tax, employee NI and other deductions | `payroll_run_lines.net_pay` |
| **Employer cost** | Gross pay + employer NI | Derived, as in [pay run NI totals](./pay-run-ni-totals.md) |
| **Owed to HMRC** | Income tax + employee NI + employer NI | Derived |
| **Payable to workers** | Net pay | Derived |

A line whose arithmetic fails (`gross - income tax - employee NI - other
deductions != net`) is refused, not repaired.

All amounts are `Decimal` to two places, ROUND_HALF_UP; a float is refused.

## 3. The views

| View | Grain | Shows |
|---|---|---|
| Per period | One row per pay period of the tax year | The six measures and both liabilities, and which runs fed the period |
| Year to date, workforce | One row | The same, summed from the start of the tax year to the as-at period |
| Year to date, per worker | One row per worker | The same, for each worker, ordered by employee id |

The three views are consistent by construction and by test: the period rows up
to the as-at period add up to the workforce row, and the per-worker rows add up
to the workforce row.

**As-at period.** Year to date runs to the period chosen in the pay period
filter. With no filter it runs to the **latest period that has a run**, or to the
first period if none has.

## 4. Filters

| Filter | Effect |
|---|---|
| Pay period | Shows that one period, and moves the year-to-date as-at point to it |
| Pay frequency | Keeps only runs of that frequency (case-insensitive) |
| Cost centre | Keeps only the lines in that cost centre. A line with no cost centre is held under `UNASSIGNED`, so it can still be found |

Filters combine. They narrow what is *shown*; they never change what is *checked*:
the tie-out in §7 is always run on whole runs, before any filter, so a
cost-centre view cannot hide a run that does not add up.

A worker who moved cost centre during the year is counted under each, and the
per-worker row lists every cost centre they were paid in.

## 5. Periods with no run show zero

The dashboard is given every pay period of the tax year and shows every one.
A period with no run is a row of **zeros**, with a run count of `0`, not a
missing row. A reader can tell "nothing was paid" from "the period fell off the
report". The same holds when a filter leaves a period with no lines.

Two runs in one period (for example a monthly run and a supplementary run) are
summed into that period, and both run ids are listed.

## 6. Tenant scoping

Every run and every line carries its `tenant_id`, and the dashboard is built for
one tenant. If **any** run or line belongs to another employer, the dashboard
refuses to build at all and reports how many other tenants' records it was
given. It does not drop the stray rows and carry on.

That is deliberate. Row-level security in the database is the first line of
defence; this is the second. A stray row means a query was not scoped, and the
right response to that is an error somebody sees, not a quietly correct total
that hides a leak.

Every row of the export also names the tenant and tax year, so a file shows whose
figures it holds.

## 7. Tie-out

Two checks, both run before any figure is shown:

| Check | Code | Rule |
|---|---|---|
| Stored run totals | `PR-DASH-01` | For every run, the sum of its lines equals each stored run total (the five measures and employer cost), to the penny |
| Ledger evidence | `PR-DASH-02` | When ledger control totals are supplied, each run's stored totals equal the ledger's for all five measures |

The ledger is optional input, but when given it must cover **every run** and
every measure: a run or measure the ledger does not supply is an error, so
missing evidence cannot pass as agreement. A dashboard that has been checked
against the ledger says so (`ledger_checked`).

A failure names the run, the measure and both figures.

## 8. Export

A CSV in the shared finance formatting (`app/core/report_export.py`): UTF-8
**with a byte-order mark**, every field quoted, LF line ends, two-place money, and
an empty cell where a figure does not apply.

Rows, in order:

1. `period` - one per shown period, including the empty ones;
2. `ytd_total` - the workforce year to date, as at the as-at period;
3. `ytd_worker` - one per worker, ordered by employee id.

## 9. Suggested layout

For whoever builds the screen. The numbers above are the contract; this is how
they are meant to read.

| Area | Content |
|---|---|
| Header tiles | Year-to-date gross pay, employer cost, owed to HMRC, payable to workers |
| Period table | One row per pay period, the six measures and both liabilities; empty periods in the same table, in zeros |
| Liabilities | Owed to HMRC and payable to workers by period, side by side |
| Worker table | Year to date per worker, sortable, with the cost centre |
| Filter bar | Pay period, pay frequency, cost centre |

Tiles and tables read the same figures, so a tile and the table beneath it cannot
disagree.

## 10. Known gaps

1. **"Owed to HMRC" is the gross PAYE liability.** It is income tax plus both NI
   amounts. It does not net off statutory pay recoveries or the employment
   allowance, and does not include student loan deductions, CIS, or the
   apprenticeship levy. It also carries no due date.
2. **Other deductions are not itemised.** They are one figure, so the net
   arithmetic is checked but pension and student loan cannot be shown apart.
3. **Pay periods come from the caller.** The pay calendar is not modelled here.
4. **No pay run tables yet.** The inputs are plain values. Neither
   `pay_runs.income_tax_total` nor a per-line cost centre exists as a column yet.
5. **One tax year at a time.** A run from another tax year is refused.
6. **Ledger evidence is passed in.** This module does not read the ledger.
7. **No screen.** This defines the data and the layout; building the page is
   separate work.

## 11. Acceptance

- Every total ties to the stored pay run totals and the ledger evidence.
- A user of one employer sees only that employer's figures.
- Pay periods with no run show zero, not a missing row.
- Filters for pay period, pay frequency and cost centre are supported.
