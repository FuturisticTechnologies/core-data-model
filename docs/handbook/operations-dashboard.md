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
