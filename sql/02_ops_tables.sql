-- Ops tables: the pipeline's logbook. Safe to run many times (IF NOT EXISTS).

CREATE TABLE IF NOT EXISTS ops.pipeline_run (
  run_id bigserial PRIMARY KEY,
  step text,
  started_at timestamptz DEFAULT now(),
  finished_at timestamptz,
  status text CHECK (status IN ('running','success','failed','skipped')),
  rows_in int, rows_inserted int, rows_updated int, rows_unchanged int, rows_rejected int,
  message text
);

CREATE TABLE IF NOT EXISTS ops.file_load_log (
  file_name text, sha256 text, run_id bigint,
  rows_in_file int, rows_inserted int, rows_updated int, rows_unchanged int, rows_rejected int,
  loaded_at timestamptz DEFAULT now(),
  PRIMARY KEY (file_name, sha256)
);

CREATE TABLE IF NOT EXISTS ops.rejected_records (
  reject_id bigserial PRIMARY KEY,
  run_id bigint, source_file text, record_id text, rule_id text, reason text,
  raw_payload jsonb,
  rejected_at timestamptz DEFAULT now()
);

CREATE TABLE IF NOT EXISTS ops.record_change_log (
  change_id bigserial PRIMARY KEY,
  table_name text, pk text, old_hash text, new_hash text, changed_fields text[],
  run_id bigint,
  changed_at timestamptz DEFAULT now()
);

CREATE TABLE IF NOT EXISTS ops.load_watermark (
  source text PRIMARY KEY,
  last_loaded_date date,
  last_loaded_at timestamptz
);

CREATE TABLE IF NOT EXISTS ops.dq_result (
  run_id bigint, check_id text, severity text, passed boolean, failing_rows int, detail text,
  checked_at timestamptz DEFAULT now()
);

CREATE TABLE IF NOT EXISTS ops.cleaning_log (
  run_id bigint, dataset text, issue text, rows_affected bigint, action text,
  rows_before bigint, rows_after bigint,
  logged_at timestamptz DEFAULT now()
);

CREATE TABLE IF NOT EXISTS ops.kpi_threshold (
  metric text PRIMARY KEY,
  comparison text CHECK (comparison IN ('lte','lt','gte','gt')),
  threshold numeric, window_days int, min_n int,
  active boolean DEFAULT true
);

CREATE TABLE IF NOT EXISTS ops.kpi_alert_log (
  run_id bigint, metric text, current_value numeric, previous_value numeric,
  threshold numeric, n int, fired boolean,
  evaluated_at timestamptz DEFAULT now()
);

-- One row only: the gate numbers copied from config/gates.yaml at init-db.
CREATE TABLE IF NOT EXISTS ops.gate_values (
  id int PRIMARY KEY DEFAULT 1 CHECK (id = 1),
  comparison_min_n int NOT NULL,
  alert_min_n int NOT NULL,
  rfm_min_clients int NOT NULL,
  ltv_min_clients int NOT NULL,
  forecast_min_months int NOT NULL,
  yoy_min_months int NOT NULL,
  ml_min_leads int NOT NULL,
  ml_min_wins int NOT NULL
);

-- Written by the 'experiment' step (Stage 11). Lives in mart because dashboards read it; build-marts never drops it.
-- One row per metric and arm (A, B), plus one comparison row (arm 'B-A') once outcomes are unlocked.
CREATE TABLE IF NOT EXISTS mart.experiment_result (
  exp_id text NOT NULL,
  run_at timestamptz NOT NULL DEFAULT now(),
  scope text NOT NULL,
  metric text NOT NULL,
  arm text NOT NULL,
  n int NOT NULL,
  mean_value numeric, ci_low numeric, ci_high numeric,
  effect_abs numeric, effect_rel numeric, p_value numeric,
  test_name text,
  underpowered boolean NOT NULL,
  decision_note text
);