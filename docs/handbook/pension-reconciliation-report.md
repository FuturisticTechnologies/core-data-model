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

## 3. Causes

A difference is explained by one or more recorded causes. Each explanation carries
an employee and an employer amount, signed like the difference.

| Cause | Typical case | Usual sign |
|---|---|---|
| `late_joiner` | Worker was enrolled after the schedule cut-off, so the platform calculated contributions the provider has not received yet | Positive |
| `opt_out_refund` | Worker opted out within the opt-out period and was refunded, so the schedule excludes what the platform calculated | Positive |
| `leaver` | Worker left, and the schedule still carries a contribution the platform no longer calculates | Negative |
| `backdated_correction` | A correction for an earlier period is in this schedule (or in this run) and not in the other | Either |
| `provider_adjustment` | The provider changed an amount for its own reasons, for example a rounding or a re-allocation | Either |

Several explanations for one worker are allowed, including several of the same
cause; they are summed per cause.

## 4. Every difference has a cause

The explanations for a worker must **add up to the difference exactly**, for the
employee and the employer amounts separately.

- A difference with no explanation, or only part of one, is refused.
- An explanation that overshoots the difference is refused too: a cause that
  accounts for more than the difference means the record is wrong.
- All unexplained workers are listed in one error (check code `PEN-REC-03`), so
  the reconciliation is fixed in one pass rather than one worker at a time.
- There is **no catch-all cause**. If none of the causes above fits, the list is
  extended in code and agreed with finance; it is not papered over with "other".

No report is produced for a run with an unexplained difference. A report that
shows an unexplained gap is a report someone has to chase, and the point of this
one is that nobody has to.

## 5. Workers assessed as not eligible

Auto-enrolment assesses every worker into one of three outcomes:

| Outcome | Meaning |
|---|---|
| `eligible_jobholder` | Must be enrolled and contributing |
| `non_eligible_jobholder` | May opt in; the employer contributes if they do |
| `entitled_worker` | May ask to join; the employer need not contribute |

Workers who are not eligible are **shown, with their outcome**, not omitted. A
zero contribution for a non-eligible worker is the expected result and appears as
a `matched` row with `0.00`. If the schedule does hold an amount for a non-eligible
worker, that is a difference like any other and needs a cause.

The report counts workers per outcome, so a reader can see at a glance how many
were assessed out.

## 6. Tie-outs

Two checks run before any comparison is trusted:

| Check | Code | Rule |
|---|---|---|
| Schedule control totals | `PEN-REC-02` | The provider schedule's printed employee and employer totals equal the sum of its lines |
| Stored pay run totals | `PEN-REC-01` | The platform's calculated totals equal `pay_runs.employee_pension_total` and `pay_runs.employer_pension_total`, to the penny |

A schedule that does not add up cannot be the other side of a reconciliation, as
any difference against it might be the schedule's own. And report totals that do
not tie to the stored pay run are a defect in the run, not a pension difference.
Each failure names the column and both figures.

## 7. Export

A CSV for the client's finance team, in the formatting rules shared with every
finance export (`app/core/report_export.py`): UTF-8 **with a byte-order mark**,
every field quoted, LF line ends, money to two decimal places with no thousands
separator, and an empty cell where a figure does not apply.

Rows, in order:

1. `worker` - one per worker. `status` is `matched` or `explained`; `causes` lists
   the cause codes; `cause_detail` reads `cause=employee/employer` for each, signed
   like the difference.
2. `cause` - one per cause used in the run, giving that cause's share of the run
   difference and the number of workers it touches.
3. `run_total` - calculated and schedule totals and their difference.

The `cause` rows **add up to the `run_total` difference**, for both amounts, so
the run difference can be read as a list of reasons.

## 8. Known gaps

1. **No pension tables yet.** M9 has not added contribution or schedule models.
   The report takes plain values, and the stored totals it ties to
   (`employee_pension_total`, `employer_pension_total`) are not columns on
   `pay_runs` yet.
2. **The schedule is passed in already parsed.** Reading a provider's file format
   belongs to the M9 adapter layer.
3. **Where explanations are recorded is undecided.** The report needs them as
   input; whether they are keyed by payroll, produced by the adapter, or both, is
   for M9 to settle.
4. **One schedule per run.** A provider that takes a contribution file on a
   different cadence to the pay run needs a mapping this report does not provide.

## 9. Acceptance

- Every difference is attributable to a specific cause; an unexplained one stops
  the report.
- Report totals tie back to the stored pay run totals.
- Workers assessed as not eligible appear with their outcome.
- The export opens in Excel with no character corruption.
