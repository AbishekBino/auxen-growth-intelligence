-- Indexes for the retail mart tables (blueprint 8.5). Run only when retail data is loaded. Safe to run again.
-- scripts/perf_benchmark.py drops and recreates exactly these indexes to measure their effect.

CREATE INDEX IF NOT EXISTS ix_sales_customer ON mart.fact_sales_line (customer_key, date_key);
CREATE INDEX IF NOT EXISTS ix_sales_product ON mart.fact_sales_line (product_key);
CREATE INDEX IF NOT EXISTS ix_sales_date ON mart.fact_sales_line (date_key);
CREATE INDEX IF NOT EXISTS ix_sales_invoice ON mart.fact_sales_line (invoice_no);

ANALYZE mart.dim_customer;
ANALYZE mart.dim_product;
ANALYZE mart.dim_country;
ANALYZE mart.fact_sales_line;
ANALYZE mart.fact_invoice;
