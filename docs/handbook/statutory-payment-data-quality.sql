-- Statutory payment data quality checks (SNOV-444)
--
-- Generated from backend/app/core/data_quality.py (STATUTORY_CHECKS). Do not
-- edit by hand: change the check there, and test_statutory_data_quality keeps
-- this file in step with the code.
--
-- Run the count query for each check. A count of 0 is a pass. A non-zero count
-- means rows exist that should not, and the detail query names them as
-- tenant_id, pay_run_id and employee_id. Amounts are never selected.
--
-- Tables used: statutory_payments, eligibility_assessments, statutory_payment_evidence
-- and tenants. These are PROVISIONAL: none of them is in the application schema yet.
-- If a table is absent the scheduled run reports the check as NOT RUN, which is
-- not a pass.

-- DQ-05  every statutory payment has a recorded eligibility assessment
-- requires: statutory_payments, eligibility_assessments
-- count of offending records:
SELECT COUNT(*) FROM statutory_payments AS p LEFT JOIN eligibility_assessments AS e ON e.tenant_id = p.tenant_id AND e.employee_id = p.employee_id AND e.pay_run_id = p.pay_run_id AND e.scheme = p.scheme WHERE e.id IS NULL;

-- detail (first 20 offending records):
SELECT p.tenant_id, p.pay_run_id, p.employee_id FROM statutory_payments AS p LEFT JOIN eligibility_assessments AS e ON e.tenant_id = p.tenant_id AND e.employee_id = p.employee_id AND e.pay_run_id = p.pay_run_id AND e.scheme = p.scheme WHERE e.id IS NULL ORDER BY p.tenant_id, p.pay_run_id, p.employee_id LIMIT 20;


-- DQ-06  every statutory payment belongs to an existing tenant
-- requires: statutory_payments, tenants
-- count of offending records:
SELECT COUNT(*) FROM statutory_payments AS p LEFT JOIN tenants AS t ON t.id = p.tenant_id WHERE t.id IS NULL;

-- detail (first 20 offending records):
SELECT p.tenant_id, p.pay_run_id, p.employee_id FROM statutory_payments AS p LEFT JOIN tenants AS t ON t.id = p.tenant_id WHERE t.id IS NULL ORDER BY p.pay_run_id, p.employee_id LIMIT 20;


-- DQ-07  no worker is paid beyond the maximum entitlement for the scheme
-- requires: statutory_payments
-- count of offending records:
SELECT COUNT(*) FROM (WITH limit_weeks(scheme, max_weeks) AS (VALUES ('SSP', 28), ('SMP', 39), ('SPP', 2)), spells AS (SELECT p.tenant_id, p.employee_id, p.scheme, p.entitlement_spell_id, SUM(p.weeks) AS weeks_paid, MAX(p.pay_run_id) AS pay_run_id FROM statutory_payments AS p GROUP BY p.tenant_id, p.employee_id, p.scheme, p.entitlement_spell_id) SELECT s.tenant_id, s.pay_run_id, s.employee_id FROM spells AS s JOIN limit_weeks AS m ON m.scheme = s.scheme WHERE s.weeks_paid > m.max_weeks) AS over;

-- detail (first 20 offending records):
WITH limit_weeks(scheme, max_weeks) AS (VALUES ('SSP', 28), ('SMP', 39), ('SPP', 2)), spells AS (SELECT p.tenant_id, p.employee_id, p.scheme, p.entitlement_spell_id, SUM(p.weeks) AS weeks_paid, MAX(p.pay_run_id) AS pay_run_id FROM statutory_payments AS p GROUP BY p.tenant_id, p.employee_id, p.scheme, p.entitlement_spell_id) SELECT s.tenant_id, s.pay_run_id, s.employee_id FROM spells AS s JOIN limit_weeks AS m ON m.scheme = s.scheme WHERE s.weeks_paid > m.max_weeks ORDER BY s.tenant_id, s.employee_id LIMIT 20;


-- DQ-08  statutory payment evidence totals equal the sum of the payment lines
-- requires: statutory_payments, statutory_payment_evidence
-- count of offending records:
SELECT COUNT(*) FROM (WITH keys AS (SELECT tenant_id, pay_run_id, scheme FROM statutory_payment_evidence UNION SELECT tenant_id, pay_run_id, scheme FROM statutory_payments), evidence AS (SELECT tenant_id, pay_run_id, scheme, SUM(total_amount) AS evidence_total FROM statutory_payment_evidence GROUP BY tenant_id, pay_run_id, scheme), lines AS (SELECT tenant_id, pay_run_id, scheme, SUM(amount) AS line_total FROM statutory_payments GROUP BY tenant_id, pay_run_id, scheme) SELECT k.tenant_id, k.pay_run_id FROM keys AS k LEFT JOIN evidence AS e ON e.tenant_id = k.tenant_id AND e.pay_run_id = k.pay_run_id AND e.scheme = k.scheme LEFT JOIN lines AS l ON l.tenant_id = k.tenant_id AND l.pay_run_id = k.pay_run_id AND l.scheme = k.scheme WHERE COALESCE(e.evidence_total, 0) <> COALESCE(l.line_total, 0)) AS mismatch;

-- detail (first 20 offending records):
SELECT m.tenant_id, m.pay_run_id, NULL AS employee_id FROM (WITH keys AS (SELECT tenant_id, pay_run_id, scheme FROM statutory_payment_evidence UNION SELECT tenant_id, pay_run_id, scheme FROM statutory_payments), evidence AS (SELECT tenant_id, pay_run_id, scheme, SUM(total_amount) AS evidence_total FROM statutory_payment_evidence GROUP BY tenant_id, pay_run_id, scheme), lines AS (SELECT tenant_id, pay_run_id, scheme, SUM(amount) AS line_total FROM statutory_payments GROUP BY tenant_id, pay_run_id, scheme) SELECT k.tenant_id, k.pay_run_id FROM keys AS k LEFT JOIN evidence AS e ON e.tenant_id = k.tenant_id AND e.pay_run_id = k.pay_run_id AND e.scheme = k.scheme LEFT JOIN lines AS l ON l.tenant_id = k.tenant_id AND l.pay_run_id = k.pay_run_id AND l.scheme = k.scheme WHERE COALESCE(e.evidence_total, 0) <> COALESCE(l.line_total, 0)) AS m ORDER BY m.tenant_id, m.pay_run_id LIMIT 20;

