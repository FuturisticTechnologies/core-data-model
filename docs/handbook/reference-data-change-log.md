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
