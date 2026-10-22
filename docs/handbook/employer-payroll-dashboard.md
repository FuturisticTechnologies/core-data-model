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
