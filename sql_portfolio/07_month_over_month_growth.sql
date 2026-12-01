-- Month-over-month growth (Q29 to Q32)
-- PostgreSQL. Run one query at a time in VS Code, or all of them with: python -m auxen_growth.analytics.portfolio run
-- Findings are written only after running on real data (blueprint rule 11); nothing here is pre-filled.

-- Q29 | Track: Retail | Techniques: CTE, LAG, month-over-month percent
-- Business question: How did retail net revenue change from month to month?
-- Why it matters: The first thing a manager asks: are we growing? This query assumes no month is completely empty. (This query is ported to MySQL and SQL Server.)
-- Expected output columns: month, net_revenue, mom_pct
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
WITH m AS (
  SELECT d.month_start AS month, SUM(f.line_amount) AS net_revenue
  FROM mart.fact_sales_line f
  JOIN mart.dim_date d ON d.date_key = f.date_key
  GROUP BY d.month_start
)
SELECT month,
       ROUND(net_revenue, 2) AS net_revenue,
       ROUND(100.0 * (net_revenue - LAG(net_revenue) OVER (ORDER BY month)) / NULLIF(LAG(net_revenue) OVER (ORDER BY month), 0), 1) AS mom_pct
FROM m
ORDER BY month;

-- Q30 | Track: Retail | Techniques: self-join on the same month a year earlier
-- Business question: How does each month compare with the same month a year earlier?
-- Why it matters: Comparing with the same month removes the seasonal effect that makes month-to-month figures misleading.
-- Expected output columns: month, net_revenue, same_month_last_year, yoy_pct
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
WITH m AS (
  SELECT d.month_start AS month, SUM(f.line_amount) AS net_revenue
  FROM mart.fact_sales_line f
  JOIN mart.dim_date d ON d.date_key = f.date_key
  GROUP BY d.month_start
)
SELECT cur.month,
       ROUND(cur.net_revenue, 2) AS net_revenue,
       ROUND(prev.net_revenue, 2) AS same_month_last_year,
       ROUND(100.0 * (cur.net_revenue - prev.net_revenue) / NULLIF(prev.net_revenue, 0), 1) AS yoy_pct
FROM m cur
LEFT JOIN m prev ON prev.month = (cur.month - interval '1 year')::date
ORDER BY cur.month;

-- Q31 | Track: Retail | Techniques: running SUM with PARTITION BY year
-- Business question: What is the year-to-date retail revenue at the end of each month?
-- Why it matters: Year-to-date shows progress against a yearly target.
-- Expected output columns: month, net_revenue, ytd_revenue
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
WITH m AS (
  SELECT d.month_start AS month, SUM(f.line_amount) AS net_revenue
  FROM mart.fact_sales_line f
  JOIN mart.dim_date d ON d.date_key = f.date_key
  GROUP BY d.month_start
)
SELECT month,
       ROUND(net_revenue, 2) AS net_revenue,
       ROUND(SUM(net_revenue) OVER (PARTITION BY date_trunc('year', month) ORDER BY month), 2) AS ytd_revenue
FROM m
ORDER BY month;

-- Q32 | Track: Auxen | Techniques: CTE, LAG
-- Business question: How did Auxen's booked revenue change from month to month?
-- Why it matters: Booked revenue is counted in the month a project starts.
-- Expected output columns: month, booked_revenue_inr, mom_pct
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
WITH m AS (
  SELECT date_trunc('month', start_date)::date AS month, SUM(revenue_inr) AS booked_revenue_inr
  FROM mart.fact_project
  WHERE start_date IS NOT NULL
  GROUP BY 1
)
SELECT month, booked_revenue_inr,
       ROUND(100.0 * (booked_revenue_inr - LAG(booked_revenue_inr) OVER (ORDER BY month)) / NULLIF(LAG(booked_revenue_inr) OVER (ORDER BY month), 0), 1) AS mom_pct
FROM m
ORDER BY month;
