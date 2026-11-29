-- Performance cases for scripts/perf_benchmark.py. Each case starts with a line: -- @case ID | Title | one-line reason.
-- The script runs each case with EXPLAIN (ANALYZE, BUFFERS), five times without the retail indexes and five times with.
-- Business question: which of our dashboard queries are slow on 1 million retail lines, and what really speeds them up?
-- Why it matters: a dashboard that takes 10 seconds to open does not get used. The numbers must be measured, not assumed.
-- How to read the output: docs/performance_report.md (before and after times, and how the query plan changed).
-- P1 to P3 are the three slow analytical cases from the blueprint. L1 to L3 are lookups that touch a small part of the table.
-- Markers like {{CUSTOMER_KEY}} are filled in by the script with values taken from your own data.

-- @case P1 | Cohort retention | reads every sale line, then counts customers per cohort and month
SELECT * FROM mart.v_retail_cohort_retention

-- @case P2 | Customer Pareto | adds up revenue per customer, then ranks all customers
SELECT * FROM mart.v_retail_pareto_customers

-- @case P3 | Monthly revenue (plain view) | groups every sale line by calendar month
SELECT * FROM mart.v_retail_monthly_revenue

-- @case L1 | One customer's order lines | a lookup for a busy customer (top 10 percent by lines)
SELECT invoice_no, date_key, product_key, quantity, line_amount
FROM mart.fact_sales_line WHERE customer_key = {{CUSTOMER_KEY}} ORDER BY date_key

-- @case L2 | One month of sales by product | a date range that covers about one twenty-fourth of the data
SELECT product_key, SUM(line_amount) AS revenue
FROM mart.fact_sales_line WHERE date_key BETWEEN {{DATE_FROM}} AND {{DATE_TO}} GROUP BY product_key

-- @case L3 | One invoice | a lookup of a single invoice number
SELECT * FROM mart.fact_sales_line WHERE invoice_no = '{{INVOICE_NO}}'
