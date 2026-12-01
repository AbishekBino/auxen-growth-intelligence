-- Data quality queries (Q33 to Q37)
-- PostgreSQL. Run one query at a time in VS Code, or all of them with: python -m auxen_growth.analytics.portfolio run
-- Findings are written only after running on real data (blueprint rule 11); nothing here is pre-filled.

-- Q33 | Track: Auxen | Techniques: GROUP BY ... HAVING, string_agg
-- Business question: Are there leads that look like duplicates (same date, source, service and client)?
-- Why it matters: Duplicate leads inflate the funnel and make every rate look better or worse than it is.
-- Expected output columns: created_date, source, service_interest, client_id, copies, lead_ids
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
SELECT created_date, source, service_interest,
       COALESCE(client_id, '-') AS client_id,
       COUNT(*) AS copies,
       string_agg(lead_id, ', ' ORDER BY lead_id) AS lead_ids
FROM raw.auxen_leads
GROUP BY created_date, source, service_interest, COALESCE(client_id, '-')
HAVING COUNT(*) > 1
ORDER BY created_date, source;

-- Q34 | Track: Auxen | Techniques: UNION ALL of date-logic checks
-- Business question: Which records have dates in an impossible order?
-- Why it matters: A project delivered before it started, or a lead decided before it existed, means a typing mistake.
-- Expected output columns: record_id, problem
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
SELECT lead_id AS record_id, 'outcome_date before created_date' AS problem
FROM raw.auxen_leads WHERE outcome_date < created_date
UNION ALL
SELECT lead_id, 'qualified_date before created_date'
FROM raw.auxen_leads WHERE qualified_date < created_date
UNION ALL
SELECT lead_id, 'proposal_sent_date before created_date'
FROM raw.auxen_leads WHERE proposal_sent_date < created_date
UNION ALL
SELECT project_id, 'delivery_date before start_date'
FROM raw.auxen_projects WHERE delivery_date < start_date
ORDER BY problem, record_id;

-- Q35 | Track: Auxen | Techniques: jsonb_each_text, a null profile of every column
-- Business question: How many values are missing in each column of the leads table?
-- Why it matters: Knowing which columns are mostly empty tells you which analyses you can trust.
-- Expected output columns: column_name, total_rows, null_values, null_pct
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
SELECT t.key AS column_name,
       COUNT(*) AS total_rows,
       COUNT(*) FILTER (WHERE t.value IS NULL) AS null_values,
       ROUND(100.0 * COUNT(*) FILTER (WHERE t.value IS NULL) / COUNT(*), 1) AS null_pct
FROM raw.auxen_leads l
CROSS JOIN LATERAL jsonb_each_text(to_jsonb(l)) AS t(key, value)
GROUP BY t.key
ORDER BY null_pct DESC, column_name;

-- Q36 | Track: Retail | Techniques: COUNT FILTER by line class
-- Business question: How many retail lines are cancellations, have negative quantities or no customer, split by line class?
-- Why it matters: Shows how much of the file was set aside and why.
-- Expected output columns: line_class, line_count, negative_quantity, missing_customer
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
SELECT line_class,
       COUNT(*) AS line_count,
       COUNT(*) FILTER (WHERE quantity < 0) AS negative_quantity,
       COUNT(*) FILTER (WHERE customer_id IS NULL) AS missing_customer
FROM staging.stg_retail_lines
GROUP BY line_class
ORDER BY line_count DESC, line_class;

-- Q37 | Track: Both | Techniques: scalar subqueries, UNION ALL, reconciliation
-- Business question: Do the totals in the raw tables still match the totals in the warehouse?
-- Why it matters: If they differ, a load or a rebuild lost or duplicated data.
-- Expected output columns: measure, raw_value, fact_value, difference
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
SELECT measure, raw_value, fact_value, raw_value - fact_value AS difference
FROM (
  SELECT 'lead rows' AS measure,
         (SELECT COUNT(*) FROM raw.auxen_leads)::numeric AS raw_value,
         (SELECT COUNT(*) FROM mart.fact_lead)::numeric AS fact_value
  UNION ALL
  SELECT 'project revenue',
         (SELECT COALESCE(SUM(revenue_inr), 0) FROM raw.auxen_projects),
         (SELECT COALESCE(SUM(revenue_inr), 0) FROM mart.fact_project)
  UNION ALL
  SELECT 'retail net revenue',
         (SELECT COALESCE(SUM(line_amount), 0) FROM staging.stg_retail_lines WHERE line_class IN ('sale', 'return')),
         (SELECT COALESCE(SUM(line_amount), 0) FROM mart.fact_sales_line)
) t
ORDER BY measure;
