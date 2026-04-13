# Scottish and Welsh income tax bands

Owner: Data Analyst. Ticket SNOV-149 (delivery reference PLAT-03). Reference
implementation: `backend/app/core/devolved_income_tax.py`. The band rows are in
[`devolved-income-tax-bands.csv`](./devolved-income-tax-bands.csv) and a worked
example is [`devolved-income-tax-example.csv`](./devolved-income-tax-example.csv).

[PAYE reference data](./paye-reference-data.md) (SNOV-365) covers England, Wales
and Northern Ireland and lists Scottish income tax as out of scope. This page adds
the devolved rows. It is an extension: the reference data is already keyed by
region, so the UK-wide figures are read from the existing PAYE rows and are not
copied.

## 1. Regions come from the tax code

| Prefix | Region | Example codes |
|---|---|---|
| none | Rest of the UK (England and Northern Ireland) | `1257L`, `BR`, `D0`, `D1`, `K100`, `0T`, `NT` |
| `S` | Scotland | `S1257L`, `SBR`, `SD0` to `SD3`, `SK100`, `S0T` |
| `C` | Wales | `C1257L`, `CBR`, `CD0`, `CD1`, `CK100`, `C0T` |

The region is **read from the tax code, never from the worker's address**. A
worker whose address moves does not change region until HMRC issues a new code.
Codes are read in any case and trimmed.

Not every flat code exists in every region, and the module refuses one that does
not (for example `D2` with no prefix, or `CD2`):

| Code | UK-wide and Wales | Scotland |
|---|---|---|
| `BR` | basic rate (20%) | basic rate (20%) |
| `D0` | higher rate (40%) | intermediate rate (21%) |
| `D1` | additional rate (45%) | higher rate (42%) |
| `D2` | none | advanced rate (45%) |
| `D3` | none | top rate (48%) |

`NT` has no prefix. A prefixed `NT` is refused.
