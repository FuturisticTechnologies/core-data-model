# Reference data change log per tax year

Owner: Data Analyst. Ticket SNOV-457. Reference implementation:
`backend/app/core/reference_change_log.py`. The log for the data in this repository
is [`reference-data-change-log.csv`](./reference-data-change-log.csv) and its
findings are [`reference-data-change-log-findings.csv`](./reference-data-change-log-findings.csv).
Both are produced by the code, and a test fails if either file is out of date.

This report is based on the effective-dated reference data tickets:
[PAYE](./paye-reference-data.md) (SNOV-365), [National Insurance](./ni-reference-data.md)
(SNOV-377) and the statutory payment rates (SNOV-442).

## 1. What it answers

1. What changed, in each tax year? Every rate, threshold and limit, by effective-from
   and effective-to date.
2. From what, to what, and on whose authority? The old value, the new value and the
   source record of each change.
3. Is the history sound? No row overlaps another, no gap leaves a day with no value,
   and no rate disappears when the dataset moves to a new tax year.

## 2. Inputs

Any effective-dated rows. They can come from a seed CSV, from the statutory seed
list or from the database. Each is reduced to:

| Field | From | Notes |
|---|---|---|
| dataset | the caller | `paye`, `ni` or `statutory` |
| code | `code` | The rate, threshold or limit |
| qualifier | a column the caller names | Splits one code into separate rates, such as the NI `period` (weekly, monthly, annual) |
| tax year | `tax_year`, else the year the start date is in | An explicit tax year wins |
| value | `value` | A decimal. Floats are refused |
| effective from and to | `valid_from`/`valid_to` or `effective_from`/`effective_to` | An empty end means open-ended |
| source | `source_url` | Required, and checked |

A row that cannot be read (no code, no start date, an end before the start, a value
that is not a number, a date that is not ISO) stops the report and names the row.

## 3. The change log

Rows for one rate (a code and its qualifier) are put in start-date order and
compared with the one before.

| Change type | Rule |
|---|---|
| `introduced` | the first period of a rate. No old value |
| `changed` | a later period whose value differs from the one before |
| `unchanged` | a later period with the same value. A rollover into a new period, not a change in the rate |

The log lists introductions and real changes. Rollovers can be included, for an
analyst who wants every period. The log is ordered by tax year, then start date.

Example: a statutory rate that was £118.75 a week in 2025/26 and £123.25 in 2026/27
has an `introduced` row for 2025/26 and a `changed` row for 2026/27, with old value
118.75, new value 123.25, both dates and the source.

## 4. Checks

Periods are checked in start-date order, per rate.

| Check | Meaning |
|---|---|
| `REF-OVL-01` | **Overlap.** A period starts on or before the day the previous one ends, or follows an open-ended period. Two rows with the same start date overlap |
| `REF-GAP-01` | **Gap.** One or more days are covered by no row. The number of days is named |
| `REF-COV-01` | **Coverage.** A rate has rows for a tax year, none for the next, and the dataset has rows for the next. The rate has dropped out |
| `REF-SRC-01` | **Source.** A row has no source |

Back-to-back periods are correct: one ending on 5 April and the next starting on
6 April have no gap and no overlap. A dataset that has not yet moved to a new tax
year is not flagged for it.

## 5. What the real data shows

The log covers the PAYE, NI and statutory reference data as they stand in this
repository.

- **PAYE and NI:** one tax year (2026/27), so every row is `introduced`. No overlap,
  no gap and no missing source.
- **Statutory:** two tax years, so changes are visible. Four rates changed:

| Code | 2025/26 | 2026/27 |
|---|---|---|
| `SSP_WEEKLY_RATE` | 118.75 | 123.25 |
| `SSP_WAITING_DAYS` | 3 | 0 |
| `SMP_FLAT_RATE` | 187.18 | 194.32 |
| `SPP_FLAT_RATE` | 187.18 | 194.32 |

The other statutory rates are unchanged between the two years.

**Not a defect, though it looks like one:** the 2026/27 maternity rate starts on
5 April 2026, a day before the tax year, and the 2025/26 row ends on 4 April. There
is no gap and no overlap. The row's tax year is `2026/27` because the seed names it
explicitly; a row without a tax year would be assigned the one its start date is in,
which is why an explicit value takes priority.

### Finding: the lower earnings limit is missing for 2026/27

One finding, `REF-COV-01`: **`LEL_WEEKLY` has 2025/26 rows but none for 2026/27.**

This is known and deliberate. The seed comments say the 2026/27 figure was not
confirmed, so none was seeded: a guess would be worse than the lookup failing. It
matters because the lower earnings limit is the earnings test for statutory maternity
and paternity pay. Until the published figure is seeded, those eligibility checks for
2026/27 cannot be run against rates in force. See
the statutory eligibility audit (SNOV-460) for how that is reported.

When the figure is seeded, the finding disappears and the log files change; the test
that checks the files will say so.

## 6. Export

`change_csv` and `finding_csv` write the shared finance CSV format (UTF-8 with a
byte-order mark, every field quoted, LF line endings). Values are plain decimals with
no thousands separator. An open end is an empty cell.

Change log columns:

| Column | Meaning |
|---|---|
| `tax_year` | Tax year of the period, such as `2026/27` |
| `dataset` | `paye`, `ni` or `statutory` |
| `code` | The rate, threshold or limit |
| `qualifier` | For example the NI period; empty when there is none |
| `effective_from` | First day the value applies |
| `effective_to` | Last day it applies; empty when open-ended |
| `change_type` | `introduced`, `changed` or `unchanged` |
| `old_value` | Value before; empty for an introduction |
| `new_value` | Value from this period |
| `source_url` | The source record |

Finding columns: `check`, `dataset`, `code`, `qualifier` and `detail`.

## 7. Known gaps

1. **NI category rates are not in the log.** They are percentages per category, not
   one value per code, so they need their own reader. Add them when the category rates
   change between tax years.
2. **Statutory recovery rates are not in the log.** They are held in code
   (`statutory_recovery.py`), not in the statutory seed list.
3. **Only two tax years exist** for statutory data and one for PAYE and NI, so most of
   the log is introductions. The checks are written for longer histories.
4. **Rows are read as given.** Whether a seed row matches what is in the database is a
   separate check; read the database rows with the same loader to compare them.
5. **Sources are only checked for being present.** Whether the URL still says what the
   row claims is a manual review.

## 8. Acceptance

- Every rate, threshold and limit change is listed by effective-from and effective-to
  date for each tax year.
- Each change shows its old value, new value and source record.
- No row overlaps or leaves a gap in its effective period, or the finding names it.
