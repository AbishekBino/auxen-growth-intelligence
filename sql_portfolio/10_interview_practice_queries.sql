-- Interview practice queries (Q41 to Q44)
-- PostgreSQL. Run one query at a time in VS Code, or all of them with: python -m auxen_growth.analytics.portfolio run
-- Findings are written only after running on real data (blueprint rule 11); nothing here is pre-filled.

-- Q41 | Track: Auxen | Techniques: nested subqueries without LIMIT
-- Business question: Which source has the second-highest revenue? (No LIMIT, no window function.)
-- Why it matters: A classic interview question: it tests whether you understand subqueries. Ties all appear.
-- Expected output columns: source, revenue_inr
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
WITH rev AS (
  SELECT c.channel_code AS source, COALESCE(SUM(f.revenue_inr), 0) AS revenue_inr
  FROM mart.fact_lead f
  JOIN mart.dim_channel c ON c.channel_key = f.channel_key
  GROUP BY c.channel_code
)
SELECT source, revenue_inr
FROM rev
WHERE revenue_inr = (SELECT MAX(revenue_inr) FROM rev WHERE revenue_inr < (SELECT MAX(revenue_inr) FROM rev))
ORDER BY source;

-- Q42 | Track: Auxen | Techniques: gaps and islands: LAG plus a running SUM of break flags
-- Business question: In which stretches did monthly leads grow month after month?
-- Why it matters: A growth streak is a stronger signal than one good month. The streak starts at the month before the first rise.
-- Expected output columns: streak_start, streak_end, growth_months
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
WITH m AS (
  SELECT date_trunc('month', created_date)::date AS month, COUNT(*) AS leads
  FROM mart.fact_lead
  GROUP BY 1
),
flag AS (
  SELECT month, leads,
         CASE WHEN leads > LAG(leads) OVER (ORDER BY month)
               AND month = (LAG(month) OVER (ORDER BY month) + interval '1 month')::date
              THEN 1 ELSE 0 END AS grew
  FROM m
),
grp AS (
  SELECT month, grew,
         SUM(CASE WHEN grew = 0 THEN 1 ELSE 0 END) OVER (ORDER BY month) AS island
  FROM flag
)
SELECT MIN(month) AS streak_start,
       MAX(month) AS streak_end,
       COUNT(*) FILTER (WHERE grew = 1) AS growth_months
FROM grp
GROUP BY island
HAVING COUNT(*) FILTER (WHERE grew = 1) >= 1
ORDER BY streak_start;

-- Q43 | Track: Retail | Techniques: DISTINCT, HAVING COUNT = n
-- Business question: Which retail customers bought in each of the last three months of the data?
-- Why it matters: These are the most reliably active customers.
-- Expected output columns: customer_key, active_months
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
WITH last_month AS (
  SELECT MAX(d.month_start) AS m
  FROM mart.fact_sales_line f JOIN mart.dim_date d ON d.date_key = f.date_key
),
active AS (
  SELECT DISTINCT f.customer_key, d.month_start
  FROM mart.fact_sales_line f
  JOIN mart.dim_date d ON d.date_key = f.date_key
  WHERE NOT f.is_return AND f.customer_key IS NOT NULL
    AND d.month_start > (SELECT m FROM last_month) - interval '3 months'
    AND d.month_start <= (SELECT m FROM last_month)
)
SELECT customer_key, COUNT(*) AS active_months
FROM active
GROUP BY customer_key
HAVING COUNT(*) = 3
ORDER BY customer_key;

-- Q44 | Track: Retail | Techniques: AVG versus percentile_cont
-- Business question: Is the average order value the same as the typical order value?
-- Why it matters: A few huge wholesale orders pull the mean far above the median, so quoting only the mean misleads.
-- Expected output columns: orders, mean_order_value, median_order_value, mean_minus_median
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
SELECT COUNT(*) AS orders,
       ROUND(AVG(invoice_amount), 2) AS mean_order_value,
       ROUND((percentile_cont(0.5) WITHIN GROUP (ORDER BY invoice_amount))::numeric, 2) AS median_order_value,
       ROUND(AVG(invoice_amount) - (percentile_cont(0.5) WITHIN GROUP (ORDER BY invoice_amount))::numeric, 2) AS mean_minus_median
FROM mart.fact_invoice
WHERE invoice_amount > 0;
