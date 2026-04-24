# Synthetic payroll dataset for performance and volume testing

Owner: Data Analyst. Ticket SNOV-450 (BRD NFR-03, NFR-04, NFR-05, AC-15; phase 11).
Reference implementation: `backend/app/core/synthetic_payroll.py`. A worked example
of the workers file is
[`synthetic-payroll-workers-example.csv`](./synthetic-payroll-workers-example.csv).

The requirements set volume targets: **50,000 payslips an hour per tenant** and
many employers at once ([requirements](../01-requirements.md), section 3). To
evidence them we need a dataset that is large, repeatable and contains no real
personal data. This page describes the generator that builds one.

## 1. What it makes

| Record | One per | Notes |
|---|---|---|
| Employer | employer | Numbered placeholder name and a fictional PAYE reference |
| Worker | worker | Tax code, NI category, pay frequency, director and pension-age flags |
| Contract | worker | Start date, annual salary, hours per week |
| Pay run | employer, pay frequency and period | Period dates from the start of the 2026/27 tax year |
| Payslip | worker in a pay run | Gross, tax, employee NI, other deductions, net |
