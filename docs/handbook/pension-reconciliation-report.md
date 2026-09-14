# Pension contribution reconciliation report

Owner: Data Analyst. Ticket SNOV-446 (milestone M9). Reference implementation:
`backend/app/core/pension_reconciliation.py`. The column list is
[`pension-reconciliation-columns.csv`](./pension-reconciliation-columns.csv) and a
worked example is [`pension-reconciliation-example.csv`](./pension-reconciliation-example.csv).

Each pay run the platform calculates what workers pay and what the employer owes
into the pension scheme, and a schedule of those contributions goes to the scheme
provider. The two are produced by different code and can drift apart for good
reasons (a worker opts out, a worker joins late) and bad ones. This report puts
them side by side so **every difference is explained before month end**.

It is **read-only**: it reads the calculated contributions, the delivered
schedule and the recorded explanations, and writes nothing back.

## 1. Grain

**One row per worker per pay run**, followed by one row per cause and one run
total row (see §7). Workers are ordered by worker id.

Every worker in the run appears, whether or not they are contributing. A worker
who is only in the provider schedule (and not in the run) also appears, with no
assessment outcome, because the provider holding a worker the platform does not
is itself a difference.

## 2. The comparison

For each worker, for the employee and the employer amount separately:

> **difference = calculated by the platform - held in the provider schedule**

A positive difference means the platform calculated more than the schedule holds.
A worker missing from one side counts as zero on that side. There is no
tolerance: the comparison is to the penny, because a rounding allowance is where
a real error would hide.

The run difference is the sum of the worker differences.
