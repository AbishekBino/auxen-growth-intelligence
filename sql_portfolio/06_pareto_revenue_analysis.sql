-- Pareto and revenue concentration (Q25 to Q28)
-- PostgreSQL. Run one query at a time in VS Code, or all of them with: python -m auxen_growth.analytics.portfolio run
-- Findings are written only after running on real data (blueprint rule 11); nothing here is pre-filled.

-- Q25 | Track: Auxen | Techniques: running SUM window, ROW_NUMBER
-- Business question: How much of Auxen's revenue comes from the biggest clients?
-- Why it matters: If a few clients make most of the revenue, losing one is a serious risk.
-- Expected output columns: client_id, revenue_inr, cum_share, client_pct
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
WITH r AS (
  SELECT client_key, SUM(revenue_inr) AS revenue_inr
  FROM mart.fact_project
  WHERE client_key IS NOT NULL
  GROUP BY client_key
)
SELECT d.client_id, r.revenue_inr,
       ROUND(SUM(r.revenue_inr) OVER (ORDER BY r.revenue_inr DESC, r.client_key) / SUM(r.revenue_inr) OVER (), 4) AS cum_share,
       ROUND(ROW_NUMBER() OVER (ORDER BY r.revenue_inr DESC, r.client_key)::numeric / COUNT(*) OVER (), 4) AS client_pct
FROM r
JOIN mart.dim_client d ON d.client_key = r.client_key
ORDER BY r.revenue_inr DESC, d.client_id;

-- Q26 | Track: Retail | Techniques: running SUM window, CASE classes
-- Business question: Which retail customers make up the first 80 percent of revenue?
-- Why it matters: The 80/20 rule: a small group of customers usually carries most of the sales. (This query is ported to MySQL and SQL Server.)
-- Expected output columns: customer_key, revenue, cum_share, customer_pct, abc_class
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
WITH r AS (
  SELECT customer_key, SUM(line_amount) AS revenue
  FROM mart.fact_sales_line
  WHERE NOT is_return AND customer_key IS NOT NULL
  GROUP BY customer_key
),
x AS (
  SELECT customer_key, revenue,
         SUM(revenue) OVER (ORDER BY revenue DESC, customer_key) AS cum_revenue,
         SUM(revenue) OVER () AS total_revenue,
         ROW_NUMBER() OVER (ORDER BY revenue DESC, customer_key) AS rn,
         COUNT(*) OVER () AS n
  FROM r
)
SELECT customer_key,
       ROUND(revenue, 2) AS revenue,
       ROUND(cum_revenue / NULLIF(total_revenue, 0), 4) AS cum_share,
       ROUND(rn::numeric / n, 4) AS customer_pct,
       CASE WHEN cum_revenue / NULLIF(total_revenue, 0) <= 0.80 THEN 'A'
            WHEN cum_revenue / NULLIF(total_revenue, 0) <= 0.95 THEN 'B'
            ELSE 'C' END AS abc_class
FROM x
ORDER BY revenue DESC, customer_key;

-- Q27 | Track: Retail | Techniques: running SUM window, JOIN to a lookup table
-- Business question: Which products make up classes A, B and C by revenue?
-- Why it matters: Class A products need stock and attention; class C products may be candidates to drop.
-- Expected output columns: stock_code, revenue, cum_share, abc_class
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
WITH r AS (
  SELECT product_key, SUM(line_amount) AS revenue
  FROM mart.fact_sales_line
  WHERE NOT is_return
  GROUP BY product_key
),
x AS (
  SELECT product_key, revenue,
         SUM(revenue) OVER (ORDER BY revenue DESC, product_key) AS cum_revenue,
         SUM(revenue) OVER () AS total_revenue
  FROM r
)
SELECT p.stock_code,
       ROUND(x.revenue, 2) AS revenue,
       ROUND(x.cum_revenue / NULLIF(x.total_revenue, 0), 4) AS cum_share,
       CASE WHEN x.cum_revenue / NULLIF(x.total_revenue, 0) <= 0.80 THEN 'A'
            WHEN x.cum_revenue / NULLIF(x.total_revenue, 0) <= 0.95 THEN 'B'
            ELSE 'C' END AS abc_class
FROM x
JOIN mart.dim_product p ON p.product_key = x.product_key
ORDER BY x.revenue DESC, p.stock_code;

-- Q28 | Track: Auxen | Techniques: window over an aggregate: SUM(SUM())
-- Business question: What share of total Auxen revenue does each service bring?
-- Why it matters: Shows how dependent the business is on one service.
-- Expected output columns: service, revenue_inr, share_pct
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
SELECT s.service_code AS service,
       SUM(p.revenue_inr) AS revenue_inr,
       ROUND(100.0 * SUM(p.revenue_inr) / SUM(SUM(p.revenue_inr)) OVER (), 1) AS share_pct
FROM mart.fact_project p
JOIN mart.dim_service s ON s.service_key = p.service_key
GROUP BY s.service_code
ORDER BY revenue_inr DESC, service;
