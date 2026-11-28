-- Data-quality checks on the retail data (blueprint DQ-16 and DQ-17). Run only when retail data is loaded.
-- The dates in DQ-17 come from expected_date_range in config/retail_columns.yaml.
-- Keep the percent sign out of this file.
WITH c (check_id, severity, description, ids, extra) AS (

  SELECT 'DQ-16', 'error', 'retail line with an unknown line_class', ARRAY(
    SELECT line_id::text || ' ' || line_class FROM staging.stg_retail_lines
    WHERE line_class NOT IN ('excluded_duplicate', 'excluded_non_product', 'excluded_invalid_price', 'return', 'sale')
    ORDER BY line_id), NULL

  UNION ALL SELECT 'DQ-17', 'warn', 'retail lines dated outside the expected range', ARRAY(
    SELECT line_id::text FROM raw.retail_transactions
    WHERE invoice_ts < DATE '{{DATE_START}}' OR invoice_ts >= DATE '{{DATE_END}}' + 1
    ORDER BY line_id),
    (SELECT 'file dates run ' || MIN(invoice_ts)::date || ' to ' || MAX(invoice_ts)::date
            || ', expected {{DATE_START}} to {{DATE_END}}' FROM raw.retail_transactions)
)
SELECT check_id, severity, description, cardinality(ids) AS failing_rows,
  CASE WHEN cardinality(ids) > 0
    THEN array_to_string(ids[1:5], ', ') || CASE WHEN cardinality(ids) > 5 THEN ', ...' ELSE '' END
         || COALESCE(' - ' || extra, '')
  END AS detail
FROM c
ORDER BY check_id;
