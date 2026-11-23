-- Monitoring views. Thresholds come from ops.kpi_threshold (loaded from config/kpi_thresholds.csv).
-- The "as of" date comes from the data (the latest lead, outcome or project date), never today's date.

DROP VIEW IF EXISTS mart.v_kpi_alerts CASCADE;
CREATE VIEW mart.v_kpi_alerts AS
WITH ref AS (
  SELECT GREATEST((SELECT MAX(created_date) FROM raw.auxen_leads),
                  (SELECT MAX(outcome_date) FROM raw.auxen_leads),
                  (SELECT MAX(start_date) FROM raw.auxen_projects)) AS as_of
),
leads_w AS (
  SELECT COUNT(*) FILTER (WHERE l.created_date > r.as_of - 28 AND l.created_date <= r.as_of) AS cur,
         COUNT(*) FILTER (WHERE l.created_date > r.as_of - 56 AND l.created_date <= r.as_of - 28) AS prv
  FROM raw.auxen_leads l CROSS JOIN ref r
),
rev_w AS (
  SELECT COALESCE(SUM(p.revenue_inr) FILTER (WHERE p.start_date > r.as_of - 28 AND p.start_date <= r.as_of), 0) AS cur,
         COALESCE(SUM(p.revenue_inr) FILTER (WHERE p.start_date > r.as_of - 56 AND p.start_date <= r.as_of - 28), 0) AS prv,
         COUNT(*) FILTER (WHERE p.start_date > r.as_of - 56 AND p.start_date <= r.as_of - 28) AS prv_projects
  FROM raw.auxen_projects p CROSS JOIN ref r
),
win_w AS (
  SELECT COUNT(*) FILTER (WHERE l.outcome IN ('won', 'lost')) AS decided,
         COUNT(*) FILTER (WHERE l.outcome = 'won') AS won
  FROM raw.auxen_leads l CROSS JOIN ref r
  WHERE l.outcome_date > r.as_of - 90 AND l.outcome_date <= r.as_of
),
vals AS (
  SELECT 'leads_28d_change_pct' AS metric, cur::numeric AS current_value, prv::numeric AS previous_value,
         prv::bigint AS n, ROUND(100.0 * (cur - prv) / NULLIF(prv, 0), 1) AS compared_value
  FROM leads_w
  UNION ALL
  SELECT 'revenue_28d_change_pct', cur::numeric, prv::numeric,
         prv_projects::bigint, ROUND(100.0 * (cur - prv) / NULLIF(prv, 0), 1)
  FROM rev_w
  UNION ALL
  SELECT 'decided_win_rate_90d_pct', ROUND(100.0 * won / NULLIF(decided, 0), 1), NULL::numeric,
         decided::bigint, ROUND(100.0 * won / NULLIF(decided, 0), 1)
  FROM win_w
)
SELECT t.metric, v.current_value, v.previous_value, t.threshold, v.n::int AS n,
  COALESCE(
    v.compared_value IS NOT NULL AND v.n >= t.min_n AND
    CASE t.comparison WHEN 'lte' THEN v.compared_value <= t.threshold
                      WHEN 'lt'  THEN v.compared_value <  t.threshold
                      WHEN 'gte' THEN v.compared_value >= t.threshold
                      WHEN 'gt'  THEN v.compared_value >  t.threshold END,
    false) AS fired,
  v.compared_value
FROM ops.kpi_threshold t
JOIN vals v ON v.metric = t.metric
WHERE t.active;

-- One row about the health of the pipeline. stale_data_days uses today's date on purpose: it measures how old
-- the newest lead is. rows_rejected_last_run counts the rows rejected in the latest load of each Auxen file,
-- so an unchanged re-run does not hide problems that are still open.
DROP VIEW IF EXISTS mart.v_pipeline_health CASCADE;
CREATE VIEW mart.v_pipeline_health AS
SELECT
  (SELECT started_at FROM ops.pipeline_run ORDER BY run_id DESC LIMIT 1) AS last_run_at,
  (SELECT status FROM ops.pipeline_run ORDER BY run_id DESC LIMIT 1)     AS last_status,
  COALESCE((SELECT SUM(rows_rejected) FROM (
     SELECT DISTINCT ON (file_name) rows_rejected FROM ops.file_load_log ORDER BY file_name, loaded_at DESC
  ) latest), 0)::int AS rows_rejected_last_run,
  (SELECT COUNT(*) FROM ops.dq_result
    WHERE run_id = (SELECT MAX(run_id) FROM ops.dq_result) AND severity = 'error' AND NOT passed)::int AS open_dq_errors,
  (CURRENT_DATE - (SELECT MAX(created_date) FROM raw.auxen_leads)) AS stale_data_days;
