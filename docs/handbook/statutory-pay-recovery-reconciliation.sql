-- Statutory pay recovery: reconciliation checks (SNOV-443)
--
-- STATUS: DRAFT. The tables used here are planned, not built. `pay_runs` and
-- `statutory_payments` are listed in docs/03-data-model.md (section 9) and have no
-- migration yet. Column names are provisional and must be aligned with the real
-- schema when M3/M8 land. Run these against the real tables, not the sample.
--
-- Each check returns the rows that FAIL. An empty result means the check passes.
-- Run one block per check; they are independent.


-- ---------------------------------------------------------------------------
-- Check 1: report totals tie to the ledger's statutory evidence, per run and
-- per scheme. Penny-exact comparison, no tolerance.
--
-- The ledger source is a placeholder. Replace `ledger_statutory_totals` with the
-- real ledger query once the payroll ledger exists. It must return one row per
-- run and scheme, with zero rows replaced by 0.00 so that a run with no payments
-- still appears.
-- ---------------------------------------------------------------------------
WITH report_totals AS (
    SELECT pay_run_id,
           scheme,
           ROUND(SUM(amount), 2) AS statutory_paid
    FROM statutory_payments
    GROUP BY pay_run_id, scheme
),
ledger_statutory_totals AS (
    -- PLACEHOLDER: replace with the payroll ledger's statutory evidence.
    SELECT CAST(NULL AS VARCHAR) AS pay_run_id,
           CAST(NULL AS VARCHAR) AS scheme,
           CAST(0 AS NUMERIC(14, 2)) AS ledger_paid
    WHERE FALSE
),
expected AS (
    -- Every run x every scheme, so a missing scheme cannot pass silently.
    SELECT r.id AS pay_run_id, s.scheme
    FROM pay_runs r
    CROSS JOIN (VALUES ('SSP'), ('SMP'), ('SPP')) AS s(scheme)
)
SELECT e.pay_run_id,
       e.scheme,
       COALESCE(rt.statutory_paid, 0.00) AS report_paid,
       COALESCE(lt.ledger_paid, 0.00)    AS ledger_paid
FROM expected e
LEFT JOIN report_totals rt
       ON rt.pay_run_id = e.pay_run_id AND rt.scheme = e.scheme
LEFT JOIN ledger_statutory_totals lt
       ON lt.pay_run_id = e.pay_run_id AND lt.scheme = e.scheme
WHERE COALESCE(rt.statutory_paid, 0.00) <> COALESCE(lt.ledger_paid, 0.00);


-- ---------------------------------------------------------------------------
-- Check 2: zero-payment runs appear in the report, not as gaps.
-- Every pay run must have all three scheme rows available to the report, even
-- when it has no statutory payments. This lists runs with no payments at all,
-- so they can be confirmed as genuine zero runs (not a missing load).
-- ---------------------------------------------------------------------------
SELECT r.id AS pay_run_id
FROM pay_runs r
LEFT JOIN statutory_payments p ON p.pay_run_id = r.id
WHERE p.id IS NULL;


-- ---------------------------------------------------------------------------
-- Check 3: no duplicate payments. The same payment must not be counted twice.
-- ---------------------------------------------------------------------------
SELECT pay_run_id,
       id AS payment_id,
       COUNT(*) AS copies
FROM statutory_payments
GROUP BY pay_run_id, id
HAVING COUNT(*) > 1;


-- ---------------------------------------------------------------------------
-- Check 4: no negative payments. Reversals belong in the ledger, not here.
-- ---------------------------------------------------------------------------
SELECT id AS payment_id, pay_run_id, scheme, amount
FROM statutory_payments
WHERE amount < 0;


-- ---------------------------------------------------------------------------
-- Check 5: every payment falls inside a seeded rate window for its scheme.
-- A payment outside the window has no recovery rate and must fail, not default.
-- The window list mirrors RECOVERY_RATE_ROWS in statutory_recovery.py; keep the
-- two in step.
-- ---------------------------------------------------------------------------
WITH rate_windows (tax_year, effective_from, effective_to) AS (
    VALUES (DATE '2025-04-06', DATE '2026-04-05'),
           (DATE '2026-04-06', DATE '2027-04-05')
)
SELECT p.id AS payment_id, p.pay_run_id, p.scheme, p.period_date
FROM statutory_payments p
WHERE p.scheme IN ('SMP', 'SPP')
  AND NOT EXISTS (
        SELECT 1
        FROM rate_windows w
        WHERE p.period_date BETWEEN w.effective_from AND w.effective_to
  );


-- ---------------------------------------------------------------------------
-- Check 6: SSP is never recoverable. Any SSP row carrying a recovery figure is
-- an error. The report stores recovery as derived values, so this checks the
-- report extract (CSV or table) once it exists, not the payments table.
-- ---------------------------------------------------------------------------
-- SELECT pay_run_id, scheme, recoverable_amount, compensation_amount
-- FROM statutory_report_lines
-- WHERE scheme = 'SSP' AND (recoverable_amount <> 0 OR compensation_amount <> 0);
