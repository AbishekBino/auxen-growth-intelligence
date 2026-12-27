-- Verification queries for the Retail Power BI report. Run against auxen_growth, then compare with the visual on screen.
-- Money is GBP. Percentages have one decimal.

-- R1 Page 1 cards
SELECT net_revenue, gross_sales, returns_value, return_rate_pct, orders, active_customers, aov FROM mart.v_retail_kpis;

-- R2 Page 1 repeat customer rate (customers with 2 or more orders / customers)
WITH per AS (
  SELECT customer_key, COUNT(DISTINCT invoice_no) AS invoices
  FROM mart.fact_sales_line WHERE NOT is_return AND customer_key IS NOT NULL GROUP BY customer_key
)
SELECT COUNT(*) AS customers, COUNT(*) FILTER (WHERE invoices >= 2) AS repeaters,
       ROUND(100.0 * COUNT(*) FILTER (WHERE invoices >= 2) / NULLIF(COUNT(*), 0), 1) AS repeat_rate_pct
FROM per;

-- R3 Page 1 revenue by country (map and table)
SELECT country_name, net_revenue, orders, customers, share_pct FROM mart.v_retail_country_revenue ORDER BY net_revenue DESC;

-- R4 Page 3 monthly revenue: MoM, YoY, YTD. is_partial_month = true means the last month is not fully covered by the data
SELECT month, net_revenue, orders, active_customers, aov, mom_pct, yoy_pct, ytd_revenue, is_partial_month
FROM mart.v_retail_monthly_revenue ORDER BY month;

-- R5 Page 1 return rate by month
SELECT month, gross_sales, returns_value, return_lines, return_rate_pct FROM mart.v_retail_returns ORDER BY month;

-- R6 Page 2 RFM segments (customers and revenue per segment)
SELECT segment, customers, revenue, avg_recency_days, avg_frequency, avg_monetary FROM mart.v_retail_rfm_segments ORDER BY revenue DESC;

-- R7 Page 2 cohort retention (the matrix: cohort_month by month_index)
SELECT cohort_month, month_index, cohort_size, active_customers, retention_pct
FROM mart.v_retail_cohort_retention ORDER BY cohort_month, month_index;

-- R8 Page 2 Pareto of customers: share of revenue from the top 20 percent of customers
SELECT ROUND(100 * MAX(cum_share) FILTER (WHERE entity_pct <= 0.20), 1) AS share_from_top_20pct_customers,
       COUNT(*) AS customers, COUNT(*) FILTER (WHERE abc_class = 'A') AS class_a_customers
FROM mart.v_retail_pareto_customers;
