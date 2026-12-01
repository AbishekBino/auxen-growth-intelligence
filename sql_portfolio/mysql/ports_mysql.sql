-- Ports of Q10, Q18, Q22, Q26 and Q29 to MySQL 8.
-- STATUS: executed. Run with: python scripts/run_mysql_ports.py (needs the Docker 'ports' profile).
-- The script copies the needed tables from PostgreSQL into MySQL (tables keep their names, without the 'mart.' prefix)
-- and checks that every query returns the same rows as the PostgreSQL original.
-- What changed: COUNT(*) FILTER (WHERE ...) became SUM(CASE WHEN ... THEN 1 ELSE 0 END); date_trunc('month', d)
-- became DATE_SUB(d, INTERVAL DAYOFMONTH(d) - 1 DAY); x::numeric was dropped (MySQL division is already decimal);
-- booleans are 0 and 1; the word change needs backticks because it is reserved in MySQL.

-- Q10 | Track: Auxen | Techniques: SUM(CASE) instead of FILTER
-- Business question: For each source: leads, qualified, proposals, won and win rate (MySQL).
-- Why it matters: Same question as the PostgreSQL query.
-- Expected output columns: source, leads, qualified, proposals, won, win_rate_pct
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
SELECT c.channel_code AS source,
       COUNT(*) AS leads,
       SUM(CASE WHEN f.qualified_flag = 1 THEN 1 ELSE 0 END) AS qualified,
       SUM(CASE WHEN f.proposal_sent_date IS NOT NULL THEN 1 ELSE 0 END) AS proposals,
       SUM(CASE WHEN f.outcome = 'won' THEN 1 ELSE 0 END) AS won,
       ROUND(100.0 * SUM(CASE WHEN f.outcome = 'won' THEN 1 ELSE 0 END) / NULLIF(COUNT(*), 0), 1) AS win_rate_pct
FROM fact_lead f
JOIN dim_channel c ON c.channel_key = f.channel_key
GROUP BY c.channel_code
ORDER BY leads DESC, source;

-- Q18 | Track: Auxen | Techniques: RANK, DENSE_RANK (MySQL 8 window functions)
-- Business question: Rank the lead sources by the revenue they brought in (MySQL).
-- Why it matters: Same question as the PostgreSQL query.
-- Expected output columns: source, revenue_inr, revenue_rank, revenue_dense_rank
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
WITH rev AS (
  SELECT c.channel_code AS source, COALESCE(SUM(f.revenue_inr), 0) AS revenue_inr
  FROM fact_lead f
  JOIN dim_channel c ON c.channel_key = f.channel_key
  GROUP BY c.channel_code
)
SELECT source, revenue_inr,
       RANK() OVER (ORDER BY revenue_inr DESC) AS revenue_rank,
       DENSE_RANK() OVER (ORDER BY revenue_inr DESC) AS revenue_dense_rank
FROM rev
ORDER BY revenue_rank, source;

-- Q22 | Track: Auxen | Techniques: LAG, DATE_SUB instead of date_trunc
-- Business question: How many more or fewer leads came this month than last month? (MySQL)
-- Why it matters: Same question as the PostgreSQL query.
-- Expected output columns: month, leads, previous_month_leads, change, change_pct
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
WITH m AS (
  SELECT DATE_SUB(created_date, INTERVAL DAYOFMONTH(created_date) - 1 DAY) AS month, COUNT(*) AS leads
  FROM fact_lead
  GROUP BY DATE_SUB(created_date, INTERVAL DAYOFMONTH(created_date) - 1 DAY)
)
SELECT month, leads,
       LAG(leads) OVER (ORDER BY month) AS previous_month_leads,
       leads - LAG(leads) OVER (ORDER BY month) AS `change`,
       ROUND(100.0 * (leads - LAG(leads) OVER (ORDER BY month)) / NULLIF(LAG(leads) OVER (ORDER BY month), 0), 1) AS change_pct
FROM m
ORDER BY month;

-- Q26 | Track: Retail | Techniques: running SUM window, no ::numeric cast
-- Business question: Which retail customers make up the first 80 percent of revenue? (MySQL)
-- Why it matters: Same question as the PostgreSQL query.
-- Expected output columns: customer_key, revenue, cum_share, customer_pct, abc_class
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
WITH r AS (
  SELECT customer_key, SUM(line_amount) AS revenue
  FROM fact_sales_line
  WHERE is_return = 0 AND customer_key IS NOT NULL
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
       ROUND(rn / n, 4) AS customer_pct,
       CASE WHEN cum_revenue / NULLIF(total_revenue, 0) <= 0.80 THEN 'A'
            WHEN cum_revenue / NULLIF(total_revenue, 0) <= 0.95 THEN 'B'
            ELSE 'C' END AS abc_class
FROM x
ORDER BY revenue DESC, customer_key;

-- Q29 | Track: Retail | Techniques: CTE, LAG, month-over-month percent
-- Business question: How did retail net revenue change from month to month? (MySQL)
-- Why it matters: Same question as the PostgreSQL query.
-- Expected output columns: month, net_revenue, mom_pct
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
WITH m AS (
  SELECT d.month_start AS month, SUM(f.line_amount) AS net_revenue
  FROM fact_sales_line f
  JOIN dim_date d ON d.date_key = f.date_key
  GROUP BY d.month_start
)
SELECT month,
       ROUND(net_revenue, 2) AS net_revenue,
       ROUND(100.0 * (net_revenue - LAG(net_revenue) OVER (ORDER BY month)) / NULLIF(LAG(net_revenue) OVER (ORDER BY month), 0), 1) AS mom_pct
FROM m
ORDER BY month;
