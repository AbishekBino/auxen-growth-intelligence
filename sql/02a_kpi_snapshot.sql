-- One row per headline KPI per pipeline run. History is kept: a new run adds rows, it never overwrites old runs.
-- value is NULL when the KPI is undefined (for example a rate with no leads). n is the number of rows behind the value,
-- so a report can apply the small-n gates from config/gates.yaml.
CREATE TABLE IF NOT EXISTS mart.kpi_snapshot (
  run_id bigint NOT NULL,
  snapshot_date date NOT NULL,   -- the "as of" date, taken from the data (never today's date)
  scope text NOT NULL CHECK (scope IN ('auxen', 'retail')),
  kpi text NOT NULL,
  value numeric,
  n bigint,
  PRIMARY KEY (run_id, scope, kpi)
);
