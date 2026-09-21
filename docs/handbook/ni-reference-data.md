# National Insurance reference data (2026/27)

Owner: Data Analyst. Ticket SNOV-377 (milestone M5, delivery reference M5-01).
Seed files: [`ni-reference-data.csv`](./ni-reference-data.csv) (thresholds) and
[`ni-category-rates.csv`](./ni-category-rates.csv) (rates per category). Lookup
and checks: `backend/app/core/ni_reference.py`. Tests:
`backend/tests/test_ni_reference_data.py`.

## 1. Purpose

Class 1 contributions must be reproducible. The thresholds and the category
rates are rows with validity dates, not constants in code, so:

- a 2026/27 run uses the 2026/27 figures;
- a historical run resolves the figures in force on its own pay date;
- each figure traces to the gov.uk page it came from.

## 2. Source

All 2026/27 figures come from the gov.uk page
[Rates and thresholds for employers 2026 to 2027](https://www.gov.uk/guidance/rates-and-thresholds-for-employers-2026-to-2027),
which HMRC lists as last updated 1 December 2026. Each CSV row quotes the figure
it relies on in `source_note`.

## 3. Thresholds (2026/27)

Each threshold is stored for all three pay bases: weekly, monthly and annual.

| Code | Meaning | Weekly | Monthly | Annual |
|---|---|---|---|---|
| `ST` | Secondary Threshold: employer NI starts above this | £96 | £417 | £5,000 |
| `LEL` | Lower Earnings Limit | £129 | £559 | £6,708 |
| `PT` | Primary Threshold: employee NI starts above this | £242 | £1,048 | £12,570 |
| `UEL` | Upper Earnings Limit: main employee rate ends here | £967 | £4,189 | £50,270 |
| `UST_UNDER21` | Upper secondary threshold, under 21 | £967 | £4,189 | £50,270 |
| `UST_APPRENTICE` | Upper secondary threshold, apprentice under 25 | £967 | £4,189 | £50,270 |
| `UST_VETERAN` | Upper secondary threshold, veteran | £967 | £4,189 | £50,270 |

The order must hold for every pay basis: `ST < LEL < PT < UEL`, and each upper
secondary threshold is at least `ST`. `check_threshold_order` enforces this.

## 4. Category rates (2026/27)

Rates are per category and per band, not one flat table. The band boundaries
are the thresholds above.

| Category | Employee, PT to UEL | Employee, above UEL | Employer, ST to UST | Employer, above UST | Upper secondary threshold |
|---|---|---|---|---|---|
| A | 8% | 2% | 15% | 15% | none |
| B | 1.85% | 2% | 15% | 15% | none |
| C | 0% | 0% | 15% | 15% | none |
| H | 8% | 2% | 0% | 15% | `UST_APPRENTICE` |
| J | 2% | 2% | 15% | 15% | none |
| M | 8% | 2% | 0% | 15% | `UST_UNDER21` |
| V | 8% | 2% | 0% | 15% | `UST_VETERAN` |
| Z | 2% | 2% | 0% | 15% | `UST_UNDER21` |

"None" means the employer rate applies from the Secondary Threshold with no
upper secondary threshold. The category letters match the framework catalogue
(`NI_CATEGORIES` in `payroll_framework.py`), and a test checks they agree.

## 5. Why the thresholds interact with the category

The upper secondary thresholds apply only to categories H, M, V and Z. For those
categories employer NI is nil between the Secondary Threshold and the upper
secondary threshold, then 15% above it. Modelling this as one flat table would
either repeat the thresholds for every category or lose the link between them.
The category matrix keeps the link explicit: one row says which threshold, if
any, a category's employer rate changes at.

## 6. Acceptance criteria (from SNOV-377)

| Criterion | How it is met | Test |
|---|---|---|
| Values match HMRC published NI rates for 2026/27 | Seed rows match the gov.uk page | `test_thresholds_match_the_gov_uk_figures`, `test_category_rates_match_the_gov_uk_figures` |
| Historical runs resolve rates by pay date | `threshold_in_force` and `rate_in_force` take the pay date | `test_a_pay_date_resolves_the_threshold_in_force`, `test_a_pay_date_outside_the_seeded_year_is_an_error` |
| Seed idempotent | Keys `(code, period, valid_from)` and `(category, valid_from)` are unique | `test_threshold_key_is_unique`, `test_category_key_is_unique` |

## 7. Consistency checks

Beyond the criteria, the tests check that:

- the weekly, monthly and annual figures agree to within rounding (a weekly
  figure times 52 is within £52 of the annual figure);
- the threshold order holds for each pay basis;
- the categories match the framework catalogue exactly;
- no two rows for one code or category overlap.

## 8. Scope

**In this change:** the thresholds and category rates for 2026/27, the lookup and
the checks.

**Not in this change:**

1. **Freeport and Investment Zone thresholds** (£481 per week, £2,083 per month,
   £25,000 per year, per the gov.uk page). They apply only to employees in those
   zones, which the employee record does not yet capture.
2. **Employment Allowance** (£10,500 for 2026/27, per the gov.uk page). It is an
   employer-level allowance, not a per-employee rate, so it belongs with the
   employer's own data.
3. **Class 1 calculation.** The engine that applies these figures to earnings is
   M5 engine work. This change supplies the reference data it reads.
4. **Earlier tax years.** Historical runs before 2026/27 need their own rows, with
   their own source checks, the same as the PAYE seed.

## 9. Open items

1. **Repository.** The ticket names `national-insurance`, which is not cloned
   here. The seed, lookup and tests are kept in `core-data-model` on
   `feature/SNOV-377-Seed-effective-dated-National-Insurance`. The models and
   migration belong in the national-insurance repository.
2. **Category B wording.** The gov.uk page gives no description for letter B
   beyond the table row. The label used here, "married women and widows reduced
   rate", matches the framework catalogue; confirm it against the page before
   this is final.
3. **Earlier-year seed.** See §8.4.
