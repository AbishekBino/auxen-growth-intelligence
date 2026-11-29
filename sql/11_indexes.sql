-- Indexes for the Auxen tables and the raw retail table (blueprint 8.5). Safe to run again and again.
-- Mart tables are rebuilt on every build-marts run, so this file runs at the end of every build.
-- An index is like the index at the back of a book: it finds a few rows fast without reading every page.
-- It does not help a query that has to read most of the table anyway (see docs/performance_report.md).

CREATE INDEX IF NOT EXISTS ix_fact_lead_created ON mart.fact_lead (created_date_key);
CREATE INDEX IF NOT EXISTS ix_fact_lead_channel ON mart.fact_lead (channel_key, outcome);
CREATE INDEX IF NOT EXISTS ix_fact_project_service ON mart.fact_project (service_key);
CREATE INDEX IF NOT EXISTS ix_fact_post_date ON mart.fact_post (publish_date_key);
CREATE INDEX IF NOT EXISTS ix_raw_retail_invoice ON raw.retail_transactions (invoice_no);

-- Fresh tables have no statistics yet. ANALYZE lets the planner see how big and how varied the data is.
ANALYZE mart.dim_date;
ANALYZE mart.dim_client;
ANALYZE mart.fact_lead;
ANALYZE mart.fact_lead_stage;
ANALYZE mart.fact_project;
ANALYZE mart.fact_post;
