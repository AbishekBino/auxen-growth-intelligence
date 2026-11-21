-- Rebuilt on every retail load. One row per raw line, each given exactly one line_class.
-- Order of the rules matters: the first rule that matches wins.
DROP TABLE IF EXISTS staging.stg_retail_lines;

CREATE TABLE staging.stg_retail_lines AS
WITH occurrences AS (
  SELECT line_id,
         row_number() OVER (
           PARTITION BY invoice_no, stock_code, description, quantity, invoice_ts, unit_price, customer_id, country
           ORDER BY line_id
         ) AS occurrence
  FROM raw.retail_transactions
)
SELECT
  r.line_id, r.invoice_no, r.stock_code, r.description, r.quantity, r.invoice_ts,
  r.unit_price, r.customer_id, r.country, r.source_sheet,
  CASE
    WHEN o.occurrence > 1 THEN 'excluded_duplicate'
    WHEN r.stock_code IS NULL OR r.stock_code !~ '[0-9]' THEN 'excluded_non_product'
    WHEN (r.unit_price IS NULL OR r.unit_price <= 0) AND r.invoice_no !~* '^c' THEN 'excluded_invalid_price'
    WHEN r.invoice_no ~* '^c' THEN 'return'
    ELSE 'sale'
  END AS line_class,
  (r.customer_id IS NOT NULL) AS has_customer,
  r.quantity * r.unit_price AS line_amount
FROM raw.retail_transactions r
JOIN occurrences o USING (line_id);

ALTER TABLE staging.stg_retail_lines ADD PRIMARY KEY (line_id);
CREATE INDEX ix_stg_retail_class ON staging.stg_retail_lines (line_class);
ANALYZE staging.stg_retail_lines;