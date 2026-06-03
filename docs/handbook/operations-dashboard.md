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
