# Statutory pay recovery and compensation report per pay run

Jira: [SNOV-443](https://futuristic.atlassian.net/browse/SNOV-443) · Milestone M8 · Epic SNOV-292

## Purpose

Give Finance a pay run view of the statutory payments made (SSP, SMP and SPP),
and of the amounts the employer can claim back, so the figures are ready for the
EPS handoff instead of being rebuilt by hand.

## What the report shows

For each pay run, one row per scheme, always in the order SSP, SMP, SPP:

| Column | Meaning |
|---|---|
| `statutory_paid` | Total paid under the scheme in the run |
| `recoverable_amount` | Share recoverable from HMRC (SMP and SPP only; SSP is `0.00`) |
| `compensation_amount` | Small-employer compensation on SMP and SPP |
| `total_claimable` | Recoverable + compensation |
| `payment_count`, `worker_count` | Payments behind the total, and distinct workers |

Every figure drills through to the payments behind it. Each drill-through line
cites the rate codes and percentages it used, so a figure can be traced to the
rate that produced it.

## Calculation rules

1. **SSP** is not recoverable. Recovery and compensation are `0.00` and no rate is cited.
2. **SMP and SPP**: `recoverable = amount × RECOVERY_PERCENT / 100`.
3. **Compensation** applies to SMP and SPP only, and only when the run is for a
   small employer. It is `amount × COMPENSATION_PERCENT / 100`.
4. The rate used is the one **in force on the payment's period date**, not the
   date the run was processed. A historic run therefore recalculates on the rate
   that applied then.
5. Each line is rounded to the penny, half up. Scheme totals are the sums of the
   rounded lines, so the drill-through always adds back to the totals exactly.
6. Amounts are `Decimal` at two places. Floats are refused, and a payment with
   more than two decimal places is refused rather than rounded.

## Rates

Defined in `backend/app/core/statutory_recovery.py` (`RECOVERY_RATE_ROWS`).
Seeded for 2025/26 and 2026/27, the same years as SNOV-442.

| Code | Scheme | Percent | Window |
|---|---|---|---|
| `SMP_RECOVERY_PERCENT` | SMP | 92 | 6 Apr to 5 Apr, each year seeded |
| `SMP_COMPENSATION_PERCENT` | SMP | 3 | as above |
| `SPP_RECOVERY_PERCENT` | SPP | 92 | as above |
| `SPP_COMPENSATION_PERCENT` | SPP | 3 | as above |

A period outside the seeded years raises `MissingRecoveryRateError`. It never
falls back to a default rate.

## Reconciliation to the payroll ledger

`reconcile_to_ledger` compares each scheme's `statutory_paid` with the ledger's
control total for the same run. The ledger must supply all three schemes, with
zero where it holds no payments. A missing scheme fails the check rather than
passing silently. Any difference, including one penny, is reported.

The SQL for this check is in `statutory-pay-recovery-reconciliation.sql`.

## Acceptance criteria to tests

| Acceptance criterion (SNOV-443) | Proof |
|---|---|
| Totals reconcile to the statutory payment evidence in the payroll ledger for the same run | `test_statutory_pay_run_report.py`: `test_report_ties_to_matching_ledger_control_totals`, `test_one_penny_difference_from_ledger_is_reported`, `test_ledger_missing_a_scheme_fails_rather_than_passing` |
| A run with no statutory payments shows zero rather than an empty report | `test_empty_run_reports_every_scheme_at_zero`, `test_empty_run_still_hands_off_three_eps_rows_of_zeros` |
| Recovery and compensation figures can be traced to the rates used | `test_every_recovery_line_cites_the_rate_it_used`, `test_ssp_lines_cite_no_rate_and_recover_nothing`, `test_rate_is_the_one_in_force_on_each_payment_period`, `test_payment_outside_seeded_rates_fails_the_whole_report` (in `test_statutory_pay_run_report.py`), and the rate-lookup tests in `test_statutory_recovery.py` |
| Drill-through from each total to the workers and payments behind it | `test_drill_through_lines_sum_to_scheme_totals`, `test_worker_count_is_distinct_workers` |
| Figures shaped for EPS reporting without rework | `test_eps_rows_use_fixed_columns_and_two_place_amounts` |

Rounding and money rules are covered in `test_statutory_recovery.py`
(one-penny and half-penny rounding, float refusal, decimal-place refusal).

## Example output

Generated from the code with the sample payments below. Fictional data only.

- `statutory-pay-recovery-example-eps.csv`: the EPS handoff, one row per scheme
- `statutory-pay-recovery-example-drill-through.csv`: the five payments behind it

Sample run `PR-2026-06-M1`, small employer, five payments: two SSP, two SMP for
one worker (dates 5 and 12 June), one SPP.

## Open items before release

These are the points this change does not settle. Each one blocks a release or
needs a decision.

1. **The payroll ledger and statutory payment tables do not exist yet.** Neither
   `pay_runs` nor `statutory_payments` is on any branch; both are M3/M8 work
   listed in `docs/03-data-model.md`. The report takes payments as plain input
   and the reconciliation takes ledger totals as input. Wiring the report to the
   real tables is the next step, and the reconciliation SQL must be re-run
   against them.
2. **Recovery and compensation percentages must be checked against HMRC** before
   any EPS figure is released. The 92% and 3% values are recorded in the code
   with a source URL, but the source has not been reviewed as part of this ticket.
3. **The small-employer flag is an input.** Deciding whether an employer qualifies
   for compensation depends on the previous tax year's NIC liability, which the
   payroll engine does not yet calculate. Until it does, the caller sets the flag.
4. **EPS column names are provisional.** The names in `EPS_COLUMNS` are internal
   and must be matched to the EPS field specification before handoff.
5. **SSP non-recoverability** is recorded as a rule. It should be confirmed with
   the employer's HMRC position for the year in question.
6. **Earlier tax years** (before 2025/26) are not seeded. Any run for those
   periods fails until the rates are added.
7. **No API or persistence yet.** The report is a pure calculation. A Finance
   view and an endpoint are out of scope for this change.

## Files

| File | Role |
|---|---|
| `backend/app/core/statutory_recovery.py` | Rates, money rules, per-payment recovery arithmetic |
| `backend/app/core/statutory_pay_run_report.py` | Pay run report, drill-through, ledger reconciliation, EPS rows |
| `backend/tests/test_statutory_recovery.py` | Rate lookup, rounding, refusals |
| `backend/tests/test_statutory_pay_run_report.py` | One group per acceptance criterion, plus report rules |
| `docs/handbook/statutory-pay-recovery-report.md` | This spec |
| `docs/handbook/statutory-pay-recovery-reconciliation.sql` | Reconciliation checks for the ledger tables, once they exist |
| `docs/handbook/statutory-pay-recovery-example-eps.csv` | Example EPS handoff output |
| `docs/handbook/statutory-pay-recovery-example-drill-through.csv` | Example drill-through output |
