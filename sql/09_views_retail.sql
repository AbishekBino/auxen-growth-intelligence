-- Retail views. Money is GBP. Only classes sale and return are in the facts.
-- Net revenue = sales + returns (returns are negative). AOV = gross sales / orders.

-- Segment rules, filled from config/rfm_segments.yaml right after this file runs.
DROP TABLE IF EXISTS mart.rfm_segment_rules CASCADE;
CREATE TABLE mart.rfm_segment_rules (
  priority int PRIMARY KEY,
  segment text NOT NULL,
  r_min int, r_max int, f_min int, f_max int, m_min int, m_max int
);

-- One row per customer. Recency counts from the day after the last date in the data (never today's date).
-- Frequency and money ignore return lines. Scores 1 to 5 (5 is best) from quintiles.
DROP TABLE IF EXISTS mart.retail_rfm CASCADE;
CREATE TABLE mart.retail_rfm AS
WITH snap AS (
  SELECT MAX(d.date_value) + 1 AS snapshot_date
  FROM mart.fact_sales_line f JOIN mart.dim_date d ON d.date_key = f.date_key
),
cust AS (
  SELECT f.customer_key,
    MAX(d.date_value) AS last_purchase,
    COUNT(DISTINCT f.invoice_no) FILTER (WHERE NOT f.is_return) AS frequency,
    SUM(f.line_amount) FILTER (WHERE NOT f.is_return) AS monetary
  FROM mart.fact_sales_line f JOIN mart.dim_date d ON d.date_key = f.date_key
  WHERE f.customer_key IS NOT NULL
  GROUP BY f.customer_key
  HAVING COUNT(*) FILTER (WHERE NOT f.is_return) > 0
)
SELECT c.customer_key,
  (s.snapshot_date - c.last_purchase) AS recency_days,
  c.frequency, c.monetary,
  NTILE(5) OVER (ORDER BY (s.snapshot_date - c.last_purchase) DESC, c.customer_key) AS r_score,
  NTILE(5) OVER (ORDER BY c.frequency, c.customer_key) AS f_score,
  NTILE(5) OVER (ORDER BY c.monetary, c.customer_key)  AS m_score
FROM cust c CROSS JOIN snap s;
ALTER TABLE mart.retail_rfm ADD PRIMARY KEY (customer_key);

DROP VIEW IF EXISTS mart.v_retail_rfm_scored CASCADE;
CREATE VIEW mart.v_retail_rfm_scored AS
SELECT r.*, COALESCE(s.segment, 'Unclassified') AS segment
FROM mart.retail_rfm r
LEFT JOIN LATERAL (
  SELECT x.segment FROM mart.rfm_segment_rules x
  WHERE (x.r_min IS NULL OR r.r_score >= x.r_min) AND (x.r_max IS NULL OR r.r_score <= x.r_max)
    AND (x.f_min IS NULL OR r.f_score >= x.f_min) AND (x.f_max IS NULL OR r.f_score <= x.f_max)
    AND (x.m_min IS NULL OR r.m_score >= x.m_min) AND (x.m_max IS NULL OR r.m_score <= x.m_max)
  ORDER BY x.priority LIMIT 1
) s ON true;

DROP VIEW IF EXISTS mart.v_retail_rfm_segments CASCADE;
CREATE VIEW mart.v_retail_rfm_segments AS
SELECT segment,
  COUNT(*) AS customers,
  ROUND(SUM(monetary), 2) AS revenue,
  ROUND(AVG(recency_days), 1) AS avg_recency_days,
  ROUND(AVG(frequency), 2) AS avg_frequency,
  ROUND(AVG(monetary), 2) AS avg_monetary
FROM mart.v_retail_rfm_scored
GROUP BY segment;

DROP VIEW IF EXISTS mart.v_retail_kpis CASCADE;
CREATE VIEW mart.v_retail_kpis AS
SELECT
  ROUND(SUM(line_amount), 2) AS net_revenue,
  ROUND(SUM(line_amount) FILTER (WHERE NOT is_return), 2) AS gross_sales,
  ROUND(COALESCE(-SUM(line_amount) FILTER (WHERE is_return), 0), 2) AS returns_value,
  ROUND(100.0 * COALESCE(-SUM(line_amount) FILTER (WHERE is_return), 0)
        / NULLIF(SUM(line_amount) FILTER (WHERE NOT is_return), 0), 1) AS return_rate_pct,
  COUNT(DISTINCT invoice_no) FILTER (WHERE NOT is_return) AS orders,
  COUNT(DISTINCT customer_key) FILTER (WHERE NOT is_return AND customer_key IS NOT NULL) AS active_customers,
  ROUND(SUM(line_amount) FILTER (WHERE NOT is_return)
        / NULLIF(COUNT(DISTINCT invoice_no) FILTER (WHERE NOT is_return), 0), 2) AS aov
FROM mart.fact_sales_line;

-- Calendar months from the first to the last month in the data, with empty months shown as 0.
-- is_partial_month is true for a last month that the data does not fully cover.
DROP VIEW IF EXISTS mart.v_retail_monthly_revenue CASCADE;
CREATE VIEW mart.v_retail_monthly_revenue AS
WITH bounds AS (
  SELECT date_trunc('month', MIN(d.date_value))::date AS first_month,
         date_trunc('month', MAX(d.date_value))::date AS last_month,
         MAX(d.date_value) AS last_date
  FROM mart.fact_sales_line f JOIN mart.dim_date d ON d.date_key = f.date_key
),
months AS (
  SELECT g.m::date AS month FROM bounds, generate_series(bounds.first_month, bounds.last_month, interval '1 month') AS g(m)
),
agg AS (
  SELECT d.month_start AS month,
    SUM(f.line_amount) AS net_revenue,
    SUM(f.line_amount) FILTER (WHERE NOT f.is_return) AS gross_sales,
    COUNT(DISTINCT f.invoice_no) FILTER (WHERE NOT f.is_return) AS orders,
    COUNT(DISTINCT f.customer_key) FILTER (WHERE NOT f.is_return AND f.customer_key IS NOT NULL) AS active_customers
  FROM mart.fact_sales_line f JOIN mart.dim_date d ON d.date_key = f.date_key
  GROUP BY d.month_start
),
x AS (
  SELECT m.month,
    COALESCE(a.net_revenue, 0) AS net_revenue,
    COALESCE(a.gross_sales, 0) AS gross_sales,
    COALESCE(a.orders, 0) AS orders,
    COALESCE(a.active_customers, 0) AS active_customers
  FROM months m LEFT JOIN agg a USING (month)
)
SELECT month,
  ROUND(net_revenue, 2) AS net_revenue,
  orders, active_customers,
  ROUND(gross_sales / NULLIF(orders, 0), 2) AS aov,
  ROUND(100.0 * (net_revenue - LAG(net_revenue) OVER w) / NULLIF(LAG(net_revenue) OVER w, 0), 1) AS mom_pct,
  ROUND(100.0 * (net_revenue - LAG(net_revenue, 12) OVER w) / NULLIF(LAG(net_revenue, 12) OVER w, 0), 1) AS yoy_pct,
  ROUND(SUM(net_revenue) OVER (PARTITION BY date_trunc('year', month) ORDER BY month), 2) AS ytd_revenue,
  ((month + interval '1 month')::date - 1) > (SELECT last_date FROM bounds) AS is_partial_month
FROM x
WINDOW w AS (ORDER BY month);

-- Cohort = the month of a customer's first order. month_index 0 is that month.
DROP VIEW IF EXISTS mart.v_retail_cohort_retention CASCADE;
CREATE VIEW mart.v_retail_cohort_retention AS
WITH orders AS (
  SELECT DISTINCT f.customer_key, d.month_start AS order_month
  FROM mart.fact_sales_line f JOIN mart.dim_date d ON d.date_key = f.date_key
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
GROUP BY j.cohort_month, j.month_index, s.cohort_size;

-- Pareto: entities ranked by revenue; cum_share is the running share; abc_class A = first 80 percent of revenue.
DROP VIEW IF EXISTS mart.v_retail_pareto_customers CASCADE;
CREATE VIEW mart.v_retail_pareto_customers AS
WITH r AS (
  SELECT customer_key AS entity_key, SUM(line_amount) AS revenue
  FROM mart.fact_sales_line WHERE NOT is_return AND customer_key IS NOT NULL GROUP BY customer_key
),
x AS (
  SELECT entity_key, revenue,
    SUM(revenue) OVER (ORDER BY revenue DESC, entity_key) AS cum_rev,
    SUM(revenue) OVER () AS total_rev,
    ROW_NUMBER() OVER (ORDER BY revenue DESC, entity_key) AS rn,
    COUNT(*) OVER () AS n
  FROM r
)
SELECT entity_key, revenue,
  cum_rev / NULLIF(total_rev, 0) AS cum_share,
  rn::numeric / n AS entity_pct,
  CASE WHEN cum_rev / NULLIF(total_rev, 0) <= 0.80 THEN 'A'
       WHEN cum_rev / NULLIF(total_rev, 0) <= 0.95 THEN 'B' ELSE 'C' END AS abc_class
FROM x;

DROP VIEW IF EXISTS mart.v_retail_pareto_products CASCADE;
CREATE VIEW mart.v_retail_pareto_products AS
WITH r AS (
  SELECT product_key AS entity_key, SUM(line_amount) AS revenue
  FROM mart.fact_sales_line WHERE NOT is_return GROUP BY product_key
),
x AS (
  SELECT entity_key, revenue,
    SUM(revenue) OVER (ORDER BY revenue DESC, entity_key) AS cum_rev,
    SUM(revenue) OVER () AS total_rev,
    ROW_NUMBER() OVER (ORDER BY revenue DESC, entity_key) AS rn,
    COUNT(*) OVER () AS n
  FROM r
)
SELECT entity_key, revenue,
  cum_rev / NULLIF(total_rev, 0) AS cum_share,
  rn::numeric / n AS entity_pct,
  CASE WHEN cum_rev / NULLIF(total_rev, 0) <= 0.80 THEN 'A'
       WHEN cum_rev / NULLIF(total_rev, 0) <= 0.95 THEN 'B' ELSE 'C' END AS abc_class
FROM x;

DROP VIEW IF EXISTS mart.v_retail_country_revenue CASCADE;
CREATE VIEW mart.v_retail_country_revenue AS
SELECT c.country_name,
  ROUND(SUM(f.line_amount), 2) AS net_revenue,
  COUNT(DISTINCT f.invoice_no) FILTER (WHERE NOT f.is_return) AS orders,
  COUNT(DISTINCT f.customer_key) FILTER (WHERE NOT f.is_return AND f.customer_key IS NOT NULL) AS customers,
  ROUND(100.0 * SUM(f.line_amount) / NULLIF(SUM(SUM(f.line_amount)) OVER (), 0), 1) AS share_pct
FROM mart.fact_sales_line f JOIN mart.dim_country c USING (country_key)
GROUP BY c.country_name;

DROP VIEW IF EXISTS mart.v_retail_returns CASCADE;
CREATE VIEW mart.v_retail_returns AS
SELECT d.month_start AS month,
  ROUND(SUM(f.line_amount) FILTER (WHERE NOT f.is_return), 2) AS gross_sales,
  ROUND(COALESCE(-SUM(f.line_amount) FILTER (WHERE f.is_return), 0), 2) AS returns_value,
  COUNT(*) FILTER (WHERE f.is_return) AS return_lines,
  ROUND(100.0 * COALESCE(-SUM(f.line_amount) FILTER (WHERE f.is_return), 0)
        / NULLIF(SUM(f.line_amount) FILTER (WHERE NOT f.is_return), 0), 1) AS return_rate_pct
FROM mart.fact_sales_line f JOIN mart.dim_date d ON d.date_key = f.date_key
GROUP BY d.month_start;

-- The monthly revenue view re-reads the whole fact table on every query. This materialised view saves the answer
-- once per build, so a dashboard can read 13 to 25 stored rows instead. The trade-off: it is only as fresh as the
-- last build-marts run, and building it costs one full read of the data.
DROP MATERIALIZED VIEW IF EXISTS mart.mv_retail_monthly_revenue CASCADE;
CREATE MATERIALIZED VIEW mart.mv_retail_monthly_revenue AS
SELECT * FROM mart.v_retail_monthly_revenue;
CREATE UNIQUE INDEX ix_mv_retail_monthly_revenue ON mart.mv_retail_monthly_revenue (month);
