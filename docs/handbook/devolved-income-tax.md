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

## 2. Bands for 2026/27

Band limits are written as **taxable income**, that is, income after the £12,570
allowance. The table also shows the total income each limit corresponds to, which is how
the published pages quote them.

| Region | Band | Rate | Taxable income | Total income |
|---|---|---|---|---|
| Scotland | Starter | 19% | £0 to £3,967 | £12,571 to £16,537 |
| Scotland | Basic | 20% | £3,967 to £16,956 | £16,538 to £29,526 |
| Scotland | Intermediate | 21% | £16,956 to £31,092 | £29,527 to £43,662 |
| Scotland | Higher | 42% | £31,092 to £62,430 | £43,663 to £75,000 |
| Scotland | Advanced | 45% | £62,430 to £112,570 | £75,001 to £125,140 |
| Scotland | Top | 48% | above £112,570 | above £125,140 |
| Wales | Basic | 20% | £0 to £37,700 | £12,571 to £50,270 |
| Wales | Higher | 40% | £37,700 to £112,570 | £50,271 to £125,140 |
| Wales | Additional | 45% | above £112,570 | above £125,140 |

**Sources.** The Scottish figures are from
[Income Tax in Scotland: current rates](https://www.gov.uk/scottish-income-tax),
which was read for this specification. For 2026/27 the starter and basic band
limits rose and the rates did not change; the higher, advanced and top limits are
held. The Welsh rates of income tax are set at the same level as the rest of the
UK for 2026/27, so the Welsh bands equal the UK-wide bands and a test checks that.
Welsh workers are still a separate region because their tax is reported and
accounted for separately.

**Rows must be complete.** For a region and pay date the bands must start at zero,
run without gap or overlap, and end with an open-ended band. A region with a
missing or partial set stops the calculation; there is no default.

## 3. How tax is worked out

1. The pay for the period is annualised (multiplied by the number of periods).
2. The tax code gives the treatment:
   - a normal code (`1257L`): the allowance is the number times ten (£12,570), and
     the tax is charged band by band on pay above it;
   - a `K` code: the allowance is **negative**, so the amount is added to pay;
   - `0T`: no allowance;
   - a flat code (`BR`, `D0`...): all pay is taxed at that one band's rate;
   - `NT`: no tax.
3. The annual tax is divided back by the number of periods and rounded **once**,
   half up, to the penny (shared money handling, floats refused).

Worked figures for a worker paid £2,500 a month (a £30,000 year) on `1257L` pay
£290.50 UK-wide and in Wales (£3,486.00 a year). On `S1257L` the same worker pays
£287.59 (£753.73 starter + £2,597.80 basic + £99.54 intermediate = £3,451.07 a year).

**One run, three sets of bands.** A pay run takes workers on any mix of codes. Each
is taxed on the bands their own code names, in the same run. An employee listed
twice, or a code that is not valid, stops the whole run and names the employee.

**National Insurance is not devolved.** Nothing here changes NI. The result for a
worker carries no NI figure, and a test checks that.

## 4. Export

`run_rows` and `export_csv` give one row per worker and then one total row per
region present, in the shared finance format (UTF-8 with a byte-order mark, every
field quoted, LF line endings, money to two places). The columns are `pay_date`,
`employee_id`, `tax_code`, `region`, `pay` and `tax`. The worked example uses the
three workers above.

## 5. Known gaps

1. **Annualised method only.** The calculation is exact for a worker paid the same
   each period. A worker on the cumulative basis, or with pay that varies, needs
   the year to date. That belongs in the pay run engine and is not modelled here.
2. **Personal allowance taper is not applied.** The taper is a self-assessment
   rule. PAYE gives the allowance through the tax code, which is what is used.
3. **Savings and dividend income** are taxed at UK rates everywhere and are out of
   scope, as in the PAYE reference page.
4. **Welsh figures are the UK figures.** If the Welsh Government sets different
   rates in a later year, the Welsh rows must be seeded separately; nothing in the
   code assumes they are equal.
5. **Source for Wales.** The Welsh rows cite the gov.uk income tax rates page, the
   same source as the UK-wide rows. A Welsh-specific page should replace it when
   one is agreed.
6. **No earlier tax years.** Only 2026/27 is seeded, as in the PAYE reference data.

## 6. Acceptance

- A worker on an S-prefixed code is taxed on Scottish bands within the same pay run
  as a worker on UK-wide bands.
- A C-prefixed code is taxed on Welsh bands.
- The region is resolved from the tax code, not the address.
- National Insurance is unchanged.
