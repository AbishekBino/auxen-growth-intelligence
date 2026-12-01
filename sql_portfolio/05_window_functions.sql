-- Window functions (Q18 to Q24)
-- PostgreSQL. Run one query at a time in VS Code, or all of them with: python -m auxen_growth.analytics.portfolio run
-- Findings are written only after running on real data (blueprint rule 11); nothing here is pre-filled.

-- Q18 | Track: Auxen | Techniques: RANK, DENSE_RANK, CTE
-- Business question: Rank the lead sources by the revenue they brought in.
-- Why it matters: Ties matter: RANK skips a number after a tie, DENSE_RANK does not. (This query is ported to MySQL and SQL Server.)
-- Expected output columns: source, revenue_inr, revenue_rank, revenue_dense_rank
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
WITH rev AS (
  SELECT c.channel_code AS source, COALESCE(SUM(f.revenue_inr), 0) AS revenue_inr
  FROM mart.fact_lead f
  JOIN mart.dim_channel c ON c.channel_key = f.channel_key
  GROUP BY c.channel_code
)
SELECT source, revenue_inr,
       RANK() OVER (ORDER BY revenue_inr DESC) AS revenue_rank,
       DENSE_RANK() OVER (ORDER BY revenue_inr DESC) AS revenue_dense_rank
FROM rev
ORDER BY revenue_rank, source;

-- Q19 | Track: Auxen | Techniques: ROW_NUMBER, PARTITION BY
-- Business question: What is the most recent lead of each client?
-- Why it matters: Keeping one row per client (the latest) is the standard way to remove duplicates.
-- Expected output columns: client_id, lead_id, created_date, outcome
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
SELECT client_id, lead_id, created_date, outcome
FROM (
  SELECT client_id, lead_id, created_date, outcome,
         ROW_NUMBER() OVER (PARTITION BY client_id ORDER BY created_date DESC, lead_id DESC) AS rn
  FROM raw.auxen_leads
  WHERE client_id IS NOT NULL
) x
WHERE rn = 1
ORDER BY client_id;

-- Q20 | Track: Auxen | Techniques: running SUM window
-- Business question: What is the running total of booked revenue, month by month?
-- Why it matters: Shows how fast the business accumulates revenue over the year.
-- Expected output columns: month, booked_revenue_inr, running_revenue_inr
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
SELECT month, booked_revenue_inr,
       SUM(booked_revenue_inr) OVER (ORDER BY month) AS running_revenue_inr
FROM (
  SELECT date_trunc('month', start_date)::date AS month, SUM(revenue_inr) AS booked_revenue_inr
  FROM mart.fact_project
  WHERE start_date IS NOT NULL
  GROUP BY 1
) m
ORDER BY month;

-- Q21 | Track: Auxen | Techniques: moving average (ROWS BETWEEN)
-- Business question: What is the 3-month moving average of new leads?
-- Why it matters: A moving average smooths month-to-month noise so the trend is easier to see. Months with no leads at all are not shown by this query.
-- Expected output columns: month, leads, leads_3m_avg
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
WITH m AS (
  SELECT date_trunc('month', created_date)::date AS month, COUNT(*) AS leads
  FROM mart.fact_lead
  GROUP BY 1
)
SELECT month, leads,
       ROUND(AVG(leads) OVER (ORDER BY month ROWS BETWEEN 2 PRECEDING AND CURRENT ROW), 1) AS leads_3m_avg
FROM m
ORDER BY month;

-- Q22 | Track: Auxen | Techniques: LAG, month-over-month change
-- Business question: How many more or fewer leads came this month than last month?
-- Why it matters: The simplest growth signal. (This query is ported to MySQL and SQL Server.)
-- Expected output columns: month, leads, previous_month_leads, change, change_pct
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
WITH m AS (
  SELECT date_trunc('month', created_date)::date AS month, COUNT(*) AS leads
  FROM mart.fact_lead
  GROUP BY 1
)
SELECT month, leads,
       LAG(leads) OVER (ORDER BY month) AS previous_month_leads,
       leads - LAG(leads) OVER (ORDER BY month) AS change,
       ROUND(100.0 * (leads - LAG(leads) OVER (ORDER BY month)) / NULLIF(LAG(leads) OVER (ORDER BY month), 0), 1) AS change_pct
FROM m
ORDER BY month;

-- Q23 | Track: Retail | Techniques: NTILE, three scores in one query
-- Business question: Give every retail customer a recency, frequency and monetary score from 1 to 5.
-- Why it matters: RFM scores are the base for customer segments such as Champions and At Risk.
-- Expected output columns: customer_key, recency_days, frequency, monetary, r_score, f_score, m_score
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
WITH snap AS (
  SELECT MAX(d.date_value) + 1 AS snapshot_date
  FROM mart.fact_sales_line f JOIN mart.dim_date d ON d.date_key = f.date_key
),
cust AS (
  SELECT f.customer_key,
         MAX(d.date_value) AS last_purchase,
         COUNT(DISTINCT f.invoice_no) FILTER (WHERE NOT f.is_return) AS frequency,
         SUM(f.line_amount) FILTER (WHERE NOT f.is_return) AS monetary
  FROM mart.fact_sales_line f
  JOIN mart.dim_date d ON d.date_key = f.date_key
  WHERE f.customer_key IS NOT NULL
  GROUP BY f.customer_key
  HAVING COUNT(*) FILTER (WHERE NOT f.is_return) > 0
)
SELECT c.customer_key,
       (s.snapshot_date - c.last_purchase) AS recency_days,
       c.frequency,
       ROUND(c.monetary, 2) AS monetary,
       NTILE(5) OVER (ORDER BY (s.snapshot_date - c.last_purchase) DESC, c.customer_key) AS r_score,
       NTILE(5) OVER (ORDER BY c.frequency, c.customer_key) AS f_score,
       NTILE(5) OVER (ORDER BY c.monetary, c.customer_key) AS m_score
FROM cust c CROSS JOIN snap s
ORDER BY c.customer_key;

-- Q24 | Track: Auxen | Techniques: percentile_cont (median and 90th percentile)
-- Business question: What is a typical project value: the mean, the median and the 90th percentile?
-- Why it matters: One huge project drags the mean up, so the median is often the fairer 'typical' value.
-- Expected output columns: projects, mean_revenue_inr, median_revenue_inr, p90_revenue_inr
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
SELECT COUNT(*) AS projects,
       ROUND(AVG(revenue_inr), 2) AS mean_revenue_inr,
       ROUND((percentile_cont(0.5) WITHIN GROUP (ORDER BY revenue_inr))::numeric, 2) AS median_revenue_inr,
       ROUND((percentile_cont(0.9) WITHIN GROUP (ORDER BY revenue_inr))::numeric, 2) AS p90_revenue_inr
FROM mart.fact_project;
