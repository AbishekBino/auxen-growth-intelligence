-- Retail facts. Only classes sale and return get in; excluded lines stay visible in staging.

-- Grain: one retail line.
DROP TABLE IF EXISTS mart.fact_invoice CASCADE;
DROP TABLE IF EXISTS mart.fact_sales_line CASCADE;
CREATE TABLE mart.fact_sales_line AS
SELECT
  s.line_id,
  s.invoice_no,
  cu.customer_key,                                   -- empty when the line has no customer id
  pr.product_key,
  to_char(s.invoice_ts, 'YYYYMMDD')::int AS date_key,
  co.country_key,
  s.quantity,
  s.unit_price,
  s.line_amount,
  (s.line_class = 'return') AS is_return
FROM staging.stg_retail_lines s
LEFT JOIN mart.dim_customer cu ON cu.customer_id = s.customer_id
LEFT JOIN mart.dim_product pr ON pr.stock_code = s.stock_code
LEFT JOIN mart.dim_country co ON co.country_name = COALESCE(s.country, 'Unknown')
WHERE s.line_class IN ('sale', 'return');
ALTER TABLE mart.fact_sales_line ADD PRIMARY KEY (line_id);
ALTER TABLE mart.fact_sales_line ALTER COLUMN product_key SET NOT NULL;   -- fail loudly rather than lose a line
ALTER TABLE mart.fact_sales_line ALTER COLUMN country_key SET NOT NULL;

-- Grain: one invoice.
CREATE TABLE mart.fact_invoice AS
SELECT invoice_no,
       MIN(customer_key)  AS customer_key,
       MIN(date_key)      AS date_key,
       SUM(line_amount)   AS invoice_amount,
       COUNT(*)::int      AS line_count
FROM mart.fact_sales_line
GROUP BY invoice_no;
ALTER TABLE mart.fact_invoice ADD PRIMARY KEY (invoice_no);