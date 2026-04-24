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

## 2. Scale presets

A scale is a number of employers, workers per employer, and pay runs per pay
frequency (how many periods are paid).

| Preset | Employers | Workers per employer | Pay runs | Payslips | Purpose |
|---|---|---|---|---|---|
| `smoke` | 2 | 40 | 2 | 160 | Quick checks and tests |
| `tenancy` | 500 | 20 | 1 | 10,000 | Many employers, to test tenant isolation and scoping |
| `volume` | 1 | 50,000 | 1 | 50,000 | One employer; one hour of work at the 50,000 an hour target |

`Scale.hours_at_target()` gives the hours one employer's payslips take at the
target rate, so a custom scale can say how it compares with the requirement. The
`volume` preset gives exactly 1.

A scale too small to show the whole mix (fewer than 16 workers) is refused, rather
than quietly missing categories.

## 3. Repeatable

The same seed always gives the same dataset. A test compares a SHA-256 over every
record, in order, so any change to the generator that alters the data shows up.

Each employer has **its own random stream**, so adding employers to a scale does not
change the employers already generated. A test checks this.

Nothing depends on the time or the machine: dates run from a fixed tax year start
(6 April 2026), and random choices come only from the seeded stream.

## 4. No real personal data

| Field | What is generated | Why it is safe |
|---|---|---|
| Name | `Synthetic Worker 0000006` | A numbered placeholder |
| NI number | `QQ` and six digits and a letter | The `QQ` prefix is never issued to a real person |
| Email | `worker0000006@synthetic.invalid` | `.invalid` is reserved and cannot resolve |
| Employer | `Synthetic Employer 00001` | A numbered placeholder |
| Dates and money | Drawn from the seeded stream | Not taken from any source |

`check_integrity` tests all three of the name, NI number and email rules on every
worker, and reports any that break them.
