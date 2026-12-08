# PAYE reference data (2026/27)

Owner: Data Analyst. Ticket SNOV-365 (milestone M4, delivery reference M4-01).
The seed data is in [`paye-reference-data.csv`](./paye-reference-data.csv). A test
(`backend/tests/test_paye_reference_data.py`) checks it.

## 1. Purpose

Income tax calculations must not depend on constants in code. Every band, rate
and threshold is a row with a validity period, so:

- a 2026/27 pay run uses 2026/27 values;
- a run for an earlier period uses the values in force at its pay date;
- every figure can be traced to a published source, so the answer to "why this
  threshold?" is in the data.

## 2. Source

The values come from HMRC's published rates, on the gov.uk page
[Income Tax rates and Personal Allowances](https://www.gov.uk/income-tax-rates).
That page was read for this specification. Each CSV row names it in `source_url`
and quotes the wording it relied on in `source_note`.

## 3. Values for 2026/27 (England, Wales and Northern Ireland)

| Code | Value | Unit | Meaning |
|---|---|---|---|
| `PERSONAL_ALLOWANCE` | 12,570 | £ per year | Income tax-free |
| `PA_TAPER_THRESHOLD` | 100,000 | £ per year | Allowance starts to reduce above this adjusted net income |
| `PA_TAPER_RATIO` | 0.5 | ratio | £1 of allowance lost per £2 above the taper threshold |
| `BASIC_RATE_BAND` | 37,700 | £ per year | Width of the basic band, after the allowance |
| `BASIC_RATE` | 20 | % | Basic rate |
| `HIGHER_RATE_THRESHOLD` | 50,270 | £ per year | Taxable income above which the higher rate applies |
| `HIGHER_RATE` | 40 | % | Higher rate |
| `ADDITIONAL_RATE_THRESHOLD` | 125,140 | £ per year | Income above which the additional rate applies |
| `ADDITIONAL_RATE` | 45 | % | Additional rate |

These figures are frozen by the government for 2026/27 and are not expected to
change in the year. The Personal Allowance and the bands have been held since
2021/22.

The figures are internally consistent, and the test checks this:

- `HIGHER_RATE_THRESHOLD` = `PERSONAL_ALLOWANCE` + `BASIC_RATE_BAND` (12,570 + 37,700 = 50,270).
- `ADDITIONAL_RATE_THRESHOLD` = `PA_TAPER_THRESHOLD` + 2 × `PERSONAL_ALLOWANCE` (100,000 + 25,140 = 125,140). This is the point where the allowance reaches zero.

## 4. Validity

Every row has `valid_from` and `valid_to`, as docs/03 requires. For 2026/27 they
run from 6 April 2026 to 5 April 2027. The rule for choosing a row:

> The row for a code is the one whose `valid_from` ≤ pay date ≤ `valid_to`.

A pay run uses the pay date, not the date the calculation runs. A July 2026 run
recalculated in September 2026 still uses the July rows. This matches the
behaviour confirmed in the ticket discussion.

Rows for the same code must not overlap. Exactly one row covers any given day.

## 5. Idempotent seed

The seed is keyed by `(code, valid_from)`. Re-running it inserts nothing new and
changes nothing already present. A row whose value differs from the seeded value
is an error, not an update: a published rate does not change silently.

## 6. Scope

**In scope:** Personal Allowance, the taper, and the basic, higher and additional
bands and thresholds, for England, Wales and Northern Ireland.

**Not in this seed:**

1. **Scottish income tax.** Scotland has its own bands and rates, including a
   48% top rate that applies only in Scotland. Those are a separate set of rows,
   to be added when Scottish payroll is in scope.
   They are now in [Scottish and Welsh income tax bands](./devolved-income-tax.md).
2. **Dividend and savings rates.** The gov.uk page lists basic dividend 10.75%,
   higher 35.75%, additional 39.35%, dividend allowance £500, and a 0% savings
   starting rate on £5,000. None are in the ticket's scope, so they are not seeded.
3. **Earlier tax years.** A run for 2025/26 needs 2025/26 rows. They are not
   seeded here, because this ticket asks for 2026/27 and each earlier year needs
   its own source check.

## 7. Open items

1. **Repository.** The ticket names `paye-tax-engine`, which is not a local
   clone. The seed, spec and tests are kept in `core-data-model` on
   `feature/SNOV-365-Seed-effective-dated-PAYE-reference`. The `app/models/paye.py`
   model and migration belong in `paye-tax-engine`, and the CSV is the input
   for that migration.
2. **Additional-rate boundary wording.** The gov.uk pages say "over £125,140" in
   one place and "over £125,141" after allowances in another. The difference is
   one pound of basis, not a change in the threshold. Both the spec and the CSV
   use £125,140 as the point above which 45% applies. Confirm with the engine team
   that their rule is "above", not "at or above".
3. **Earlier-year seed.** See §6.3 before any historical 2025/26 run is tested.
