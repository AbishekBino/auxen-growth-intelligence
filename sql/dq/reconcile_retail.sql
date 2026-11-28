-- Reconciliation checks for the retail data: R-06, R-07 and the retail part of R-09 (called R-09b).
-- Run only when retail data is loaded and its mart tables exist. Keep the percent sign out of this file.
WITH c (check_id, severity, description, ids, extra) AS (

  SELECT 'R-06', 'error', 'retail raw lines differ from the sum of the line classes', ARRAY(
    SELECT 'raw ' || a || ', staging ' || b || ', classes ' || cls
    FROM (SELECT (SELECT COUNT(*) FROM raw.retail_transactions) AS a,
                 (SELECT COUNT(*) FROM staging.stg_retail_lines) AS b,
                 (SELECT COUNT(*) FROM staging.stg_retail_lines
                   WHERE line_class IN ('excluded_duplicate', 'excluded_non_product', 'excluded_invalid_price', 'return', 'sale')) AS cls) x
    WHERE a <> b OR b <> cls), NULL

  UNION ALL SELECT 'R-07', 'error', 'retail net revenue differs between the facts and staging', ARRAY(
    SELECT 'facts ' || a || ' vs staging ' || b
    FROM (SELECT (SELECT COALESCE(SUM(line_amount), 0) FROM mart.fact_sales_line) AS a,
                 (SELECT COALESCE(SUM(line_amount), 0) FROM staging.stg_retail_lines WHERE line_class IN ('sale', 'return')) AS b) x
    WHERE a <> b), NULL

  UNION ALL SELECT 'R-09b', 'error', 'retail mart key that points to a missing dimension row or date', ARRAY(
    SELECT 'fact_sales_line.customer_key line ' || f.line_id FROM mart.fact_sales_line f
      WHERE f.customer_key IS NOT NULL AND NOT EXISTS (SELECT 1 FROM mart.dim_customer d WHERE d.customer_key = f.customer_key)
    UNION ALL SELECT 'fact_sales_line.product_key line ' || f.line_id FROM mart.fact_sales_line f
      WHERE NOT EXISTS (SELECT 1 FROM mart.dim_product d WHERE d.product_key = f.product_key)
    UNION ALL SELECT 'fact_sales_line.country_key line ' || f.line_id FROM mart.fact_sales_line f
      WHERE NOT EXISTS (SELECT 1 FROM mart.dim_country d WHERE d.country_key = f.country_key)
    UNION ALL SELECT 'fact_sales_line.date_key line ' || f.line_id FROM mart.fact_sales_line f
      WHERE f.date_key IS NOT NULL AND NOT EXISTS (SELECT 1 FROM mart.dim_date d WHERE d.date_key = f.date_key)), NULL
)
SELECT check_id, severity, description, cardinality(ids) AS failing_rows,
  CASE WHEN cardinality(ids) > 0
    THEN array_to_string(ids[1:5], ', ') || CASE WHEN cardinality(ids) > 5 THEN ', ...' ELSE '' END
         || COALESCE(' - ' || extra, '')
  END AS detail
FROM c
ORDER BY check_id;
