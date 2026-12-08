# Operations dashboard page

Owner: Data Analyst. Ticket SNOV-451. Reference implementation:
`backend/app/core/operations_dashboard.py`. A worked example of the export is
[`operations-dashboard-example.csv`](./operations-dashboard-example.csv).

As operations, I want inventory health, fulfilment and funnel performance on one
page, so that operational issues are visible without a request. This page defines
the four sections and every measure on them. The measures are written as pure
functions so the definitions can be tested, and the Power BI page uses the same
definitions (section 7 has the DAX).

The other dashboard in the handbook,
[the employer payroll dashboard](./employer-payroll-dashboard.md), is about payroll
totals. This one is about operations: stock, orders and payments.

## 1. Sections

| Section | Question it answers |
|---|---|
| Stock health | What needs ordering, what is overstocked, and where does the value sit? |
| Funnel | Where do customers drop out between visit and payment? |
| Payment success | How reliable is each payment gateway? |
| Returns and cancellations | Why do orders come back or stop? |

Any section with bad input stops the page with an error naming the problem. A
page that shows three sections and a quiet gap in the fourth would be read as
"nothing wrong".

## 2. Stock health

Each SKU has stock on hand, a **reorder point**, a **maximum stock**, an annual
value and its demand (mean and standard deviation per period).

| Status | Rule |
|---|---|
| Below reorder point | on hand is **less than** the reorder point |
| Overstock | on hand is **more than** the maximum stock |
| Healthy | anything else. Exactly at a limit is healthy |

The page lists the SKUs below the reorder point and the overstocked SKUs, and
counts the healthy ones.

### ABC-XYZ distribution

**ABC** ranks SKUs by annual value, highest first (equal values by SKU, so input
order never matters):

| Class | Rule |
|---|---|
| A | cumulative share of total value *before* this SKU is under 80% |
| B | under 95% |
| C | the rest |

A SKU is in the class its cumulative share before it was added falls in, so the SKU
that carries the total over 80% stays in A. If total value is zero every SKU is C.

**XYZ** is by demand variability, the coefficient of variation (standard deviation
over mean demand):

| Class | Rule |
|---|---|
| X | 0.5 or less (steady) |
| Y | over 0.5 up to 1.0 |
| Z | over 1.0, or no average demand at all |

The page shows the nine-cell matrix (AX to CZ) as a count of SKUs, with every cell
present even when empty. The counts add up to the number of SKUs, and a SKU listed
twice is refused.

## 3. Funnel

Stages are given in order, for example visit, product view, add to cart, checkout,
paid. Each stage is the number that **reached** it.

| Measure | Definition |
|---|---|
| Conversion from previous | stage count over the previous stage's count |
| Conversion from first | stage count over the first stage's count |
| Drop-off | previous count minus this count |
| Drop-off percent | drop-off over the previous count |

Rates are two-place percentages, half up. A stage after an empty stage has no rate
(blank, not 0%). A stage **larger than the one before** is refused: it means the
stages count different things, and any conversion over 100% would mislead.

## 4. Payment success, both denominators

Success is shown two ways for each gateway, and each is labelled with what it is a
share of.

| Measure | Basis | Answers |
|---|---|---|
| Success rate | **percent of attempts** | How often does a payment try succeed? Every retry counts |
| Success rate | **percent of orders** | How many orders that tried this gateway were paid through it? A retry that works counts once |

The two differ whenever customers retry. One order with a failed attempt and then a
successful one is 50% of attempts and 100% of orders. Showing only one would hide
either the friction (attempts) or the outcome (orders).

An order that tried two gateways counts once in each gateway's order figures: a
failure on the first and a success on the second is 0% of orders for the first and
100% for the second.

## 5. Returns and cancellations

Each record is an order, a kind (`return` or `cancellation`) and a reason.

- **By reason:** the count for each reason, and its share **of its own kind**,
  biggest first. A blank reason is kept as `unspecified`, never dropped.
- **Rates:** returns and cancellations as a share **of all orders**.

Reason counts add up to the kind total. The same order cannot be recorded twice for
the same kind, and a kind with more records than orders is refused, so a rate cannot
pass 100%.

## 6. Export

`export_rows` and `export_csv` give the dashboard in long format, one row per
measure, in the shared finance CSV format (UTF-8 with a byte-order mark, every
field quoted, LF line endings).

| Column | Meaning |
|---|---|
| `section` | stock, funnel, payments or exceptions |
| `group` | SKU group, funnel stage, gateway, or kind |
| `measure` | The measure name |
| `value` | The figure; empty when it cannot be worked out |
| `basis` | What the value counts or is a share of, for example `percent of attempts` |

Every rate row has a basis starting `percent of`, and a test checks that.

## 7. Power BI measures

For the Power BI page the same definitions in DAX. `Attempts` has one row per
payment attempt with a boolean `Succeeded`.

```
Attempts Total   = COUNTROWS ( Attempts )
Attempts Won     = CALCULATE ( COUNTROWS ( Attempts ), Attempts[Succeeded] = TRUE () )
Success % of attempts = DIVIDE ( [Attempts Won], [Attempts Total] )
Orders Tried     = DISTINCTCOUNT ( Attempts[OrderId] )
Orders Paid      = CALCULATE ( DISTINCTCOUNT ( Attempts[OrderId] ), Attempts[Succeeded] = TRUE () )
Success % of orders   = DIVIDE ( [Orders Paid], [Orders Tried] )
Below reorder    = COUNTROWS ( FILTER ( Stock, Stock[OnHand] < Stock[ReorderPoint] ) )
Overstock        = COUNTROWS ( FILTER ( Stock, Stock[OnHand] > Stock[MaxStock] ) )
```

`DIVIDE` returns blank for a zero denominator, matching the blank value in the
export. Label each visual with its basis, so a card never shows a bare percentage.

## 8. Known gaps

1. **Source tables are not named.** The measures take plain values. Which orders,
   stock and payment tables feed them depends on the retail data model, which is
   not in this repository.
2. **No time dimension.** The measures are for whatever period the caller selects.
   Trend lines need the same measures run per period.
3. **Funnel stages are caller-defined.** The stage names and order come from the
   analytics events; they are not fixed here.
4. **ABC value is one number.** Whether "annual value" is revenue, margin or cost of
   goods is a business choice to confirm with operations.
5. **The brief sits oddly with this payroll repository.** SNOV-451 describes a retail
   operations page. The measures are built as written; confirm that the stock and
   order data it needs exists before the page is built.

## 9. Acceptance

- Stock health shows items below reorder point, overstock and the ABC-XYZ distribution.
- Funnel conversion is shown by stage, with drop-off.
- Payment success by gateway is shown with both denominators labelled.
- Returns and cancellations are shown by reason.
