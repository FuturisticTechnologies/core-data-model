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

## 5. A mixed workforce

The first workers of a dataset are **forced** to show each value once, so coverage
does not depend on luck. The rest are weighted to look like a real workforce, mostly
standard codes, category A and monthly pay.

| Mix | Values |
|---|---|
| NI category | All 16 in the catalogue: A B C D E F H I J K L M N S V Z |
| Tax code type | standard (`1257L`, `1100L`, `1257M`, `1257N`), basic rate `BR`, higher `D0`, additional `D1`, zero allowance `0T`, no tax `NT`, `K` codes, Scottish `S` codes, Welsh `C` codes |
| Pay frequency | weekly, fortnightly, four-weekly, monthly |
| Directors | The first worker of every employer, and about 2% of the rest |
| Over State Pension age | Every worker in category C, aged 67 or more |

Ages fit the category: category C workers are 67 to 80, categories M and H are 16 to 20,
and the rest 21 to 66. State Pension age is between 66 and 67 for people working now, so
67 or more is over it on every schedule.

`coverage` counts workers in each group and `missing_coverage` lists anything
absent, for example `ni_category D`. The acceptance test is that the list is empty
for the smoke dataset.

## 6. Payslip figures are illustrative

Each payslip adds up: gross less tax, employee NI and other deductions is net. The
figures use a flat 20% tax above the free pay, 8% NI above the same figure (nil for
category C) and a 5% other deduction for two workers in three. They exist so that
the rows are internally consistent and have realistic volume.

**They are not payroll results.** Do not use them to check the calculation engine;
use the engine's own tests for that.

## 7. Integrity checks

`check_integrity` returns a list of problems and an empty list means the dataset is
sound. It checks:

- employer, worker, pay run, payslip and NI number identifiers are unique;
- every worker points at an employer that exists, and contracts match workers one to one;
- every payslip points at a real run and worker, in the same employer and pay
  frequency;
- every payslip adds up;
- the placeholder rules in section 4.

## 8. Workers file

`worker_rows` and `workers_csv` give the workers as the shared finance CSV (UTF-8
with a byte-order mark, every field quoted, LF line endings). The worked example is
the 16-worker dataset with seed 450, which shows every NI category.

| Column | Meaning |
|---|---|
| `worker_id` | Unique worker identifier, `W` and seven digits |
| `employer_id` | Employer the worker belongs to |
| `employee_number` | Employee number within the employer |
| `ni_number` | Synthetic NI number, always `QQ`-prefixed |
| `date_of_birth` | ISO date, consistent with the category |
| `tax_code` | Tax code applied |
| `tax_code_type` | Group of the tax code (standard, basic_rate, scottish, ...) |
| `ni_category` | NI category letter |
| `pay_frequency` | weekly, fortnightly, four_weekly or monthly |
| `is_director` | `yes` or `no` |
| `over_state_pension_age` | `yes` or `no` |
| `annual_salary` | Contract salary, two decimal places |

## 9. Known gaps

1. **No timing is measured here.** The generator builds the data and checks its
   shape. Measuring payslips per hour needs the pay run engine and a database.
2. **The volume preset is built in memory.** About 50,000 workers and payslips is
   comfortable; a much larger scale should be streamed to files by employer.
3. **Directors are only flagged.** Their annual earnings period NI is not modelled.
4. **One tax year.** Only 2026/27 periods are generated.
5. **Acceptance criteria text for AC-15 was not available** in the requirements,
   so the mix follows the NI category catalogue and the tax code types in the
   [tax code history](./tax-code-history.md) and [devolved income tax](./devolved-income-tax.md) pages.

## 10. Acceptance

- The same seed always produces the same dataset.
- No value in the dataset is derived from real personal data.
- The dataset covers every NI category and tax code type named above.
