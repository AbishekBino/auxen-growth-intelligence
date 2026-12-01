-- Cohorts and retention (Q14 to Q17)
-- PostgreSQL. Run one query at a time in VS Code, or all of them with: python -m auxen_growth.analytics.portfolio run
-- Findings are written only after running on real data (blueprint rule 11); nothing here is pre-filled.

-- Q14 | Track: Auxen | Techniques: CTE, GREATEST, censoring guard
-- Business question: Of the leads created each month, how many were won within 30, 60 and 90 days?
-- Why it matters: A recent cohort has not had time yet, so its figure is left empty instead of looking low.
-- Expected output columns: cohort_month, leads, won_30d, won_60d, won_90d
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
WITH ref AS (
  SELECT GREATEST((SELECT MAX(created_date) FROM mart.fact_lead),
                  (SELECT MAX(outcome_date) FROM mart.fact_lead),
                  (SELECT MAX(start_date) FROM mart.fact_project)) AS as_of
),
cohort AS (
  SELECT date_trunc('month', created_date)::date AS cohort_month,
         COUNT(*) AS leads,
         COUNT(*) FILTER (WHERE outcome = 'won' AND days_to_close <= 30) AS w30,
         COUNT(*) FILTER (WHERE outcome = 'won' AND days_to_close <= 60) AS w60,
         COUNT(*) FILTER (WHERE outcome = 'won' AND days_to_close <= 90) AS w90
  FROM mart.fact_lead
  GROUP BY 1
)
SELECT c.cohort_month, c.leads,
       CASE WHEN r.as_of >= ((c.cohort_month + interval '1 month')::date - 1) + 30 THEN c.w30 END AS won_30d,
       CASE WHEN r.as_of >= ((c.cohort_month + interval '1 month')::date - 1) + 60 THEN c.w60 END AS won_60d,
       CASE WHEN r.as_of >= ((c.cohort_month + interval '1 month')::date - 1) + 90 THEN c.w90 END AS won_90d
FROM cohort c CROSS JOIN ref r
ORDER BY c.cohort_month;

-- Q15 | Track: Retail | Techniques: CTE, self-join, month arithmetic
-- Business question: Of the customers who first bought in a month, what share came back in each later month?
-- Why it matters: The classic retention matrix: it shows how fast customers fade.
-- Expected output columns: cohort_month, month_index, cohort_size, active_customers, retention_pct
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
WITH orders AS (
  SELECT DISTINCT f.customer_key, d.month_start AS order_month
  FROM mart.fact_sales_line f
  JOIN mart.dim_date d ON d.date_key = f.date_key
  WHERE NOT f.is_return AND f.customer_key IS NOT NULL
),
first_order AS (
  SELECT customer_key, MIN(order_month) AS cohort_month FROM orders GROUP BY customer_key
),
joined AS (
  SELECT fo.cohort_month, o.customer_key,
         (EXTRACT(YEAR FROM o.order_month) * 12 + EXTRACT(MONTH FROM o.order_month)
          - EXTRACT(YEAR FROM fo.cohort_month) * 12 - EXTRACT(MONTH FROM fo.cohort_month))::int AS month_index
  FROM orders o JOIN first_order fo USING (customer_key)
),
sizes AS (
  SELECT cohort_month, COUNT(*) AS cohort_size FROM first_order GROUP BY cohort_month
)
SELECT j.cohort_month, j.month_index, s.cohort_size,
       COUNT(DISTINCT j.customer_key) AS active_customers,
       ROUND(100.0 * COUNT(DISTINCT j.customer_key) / s.cohort_size, 1) AS retention_pct
FROM joined j JOIN sizes s USING (cohort_month)
GROUP BY j.cohort_month, j.month_index, s.cohort_size
ORDER BY j.cohort_month, j.month_index;

-- Q16 | Track: Retail | Techniques: CTE, COUNT DISTINCT, COUNT FILTER
-- Business question: What share of retail customers ordered at least twice?
-- Why it matters: Repeat buyers are the foundation of a stable shop.
-- Expected output columns: customers, repeat_customers, repeat_rate_pct
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
WITH orders AS (
  SELECT customer_key, COUNT(DISTINCT invoice_no) AS orders
  FROM mart.fact_sales_line
  WHERE NOT is_return AND customer_key IS NOT NULL
  GROUP BY customer_key
)
SELECT COUNT(*) AS customers,
       COUNT(*) FILTER (WHERE orders >= 2) AS repeat_customers,
       ROUND(100.0 * COUNT(*) FILTER (WHERE orders >= 2) / NULLIF(COUNT(*), 0), 1) AS repeat_rate_pct
FROM orders;

-- Q17 | Track: Retail | Techniques: FIRST_VALUE window, cohort revenue
-- Business question: How much of a cohort's first-month revenue does it still bring in later?
-- Why it matters: Revenue retention can stay high even when customer retention falls, if the loyal customers spend more.
-- Expected output columns: cohort_month, month_index, revenue, revenue_retention_pct
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
WITH sales AS (
  SELECT f.customer_key, d.month_start AS order_month, SUM(f.line_amount) AS revenue
  FROM mart.fact_sales_line f
  JOIN mart.dim_date d ON d.date_key = f.date_key
  WHERE NOT f.is_return AND f.customer_key IS NOT NULL
  GROUP BY f.customer_key, d.month_start
),
first_month AS (
  SELECT customer_key, MIN(order_month) AS cohort_month FROM sales GROUP BY customer_key
),
cohort_rev AS (
  SELECT fm.cohort_month,
         (EXTRACT(YEAR FROM s.order_month) * 12 + EXTRACT(MONTH FROM s.order_month)
          - EXTRACT(YEAR FROM fm.cohort_month) * 12 - EXTRACT(MONTH FROM fm.cohort_month))::int AS month_index,
         SUM(s.revenue) AS revenue
  FROM sales s JOIN first_month fm USING (customer_key)
  GROUP BY fm.cohort_month, 2
)
SELECT cohort_month, month_index,
       ROUND(revenue, 2) AS revenue,
       ROUND(100.0 * revenue / NULLIF(FIRST_VALUE(revenue) OVER (PARTITION BY cohort_month ORDER BY month_index), 0), 1) AS revenue_retention_pct
FROM cohort_rev
ORDER BY cohort_month, month_index;
