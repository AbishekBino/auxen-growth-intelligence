-- Funnel and sales-pipeline views (Auxen). Dashboards bind to these exact names.
-- Every view reads the mart tables only. A funnel row says sufficient_n = false when it has fewer leads than
-- the gate comparison_min_n (config/gates.yaml), so a chart can grey it out instead of overclaiming.
-- Decided win rate = won / (won + lost). It fixes a trap: open leads are not failures yet.

DROP VIEW IF EXISTS mart.v_funnel_by_channel CASCADE;
CREATE VIEW mart.v_funnel_by_channel AS
SELECT c.channel_code, c.channel_group,
  COUNT(*) AS leads,
  COUNT(*) FILTER (WHERE f.qualified_flag) AS qualified,
  COUNT(*) FILTER (WHERE f.proposal_sent_date IS NOT NULL) AS proposals,
  COUNT(*) FILTER (WHERE f.outcome = 'won') AS won,
  COUNT(*) FILTER (WHERE f.outcome = 'lost') AS lost,
  ROUND(100.0 * COUNT(*) FILTER (WHERE f.outcome = 'won') / NULLIF(COUNT(*), 0), 1) AS win_rate_pct,
  ROUND(100.0 * COUNT(*) FILTER (WHERE f.outcome = 'won') / NULLIF(COUNT(*) FILTER (WHERE f.is_decided), 0), 1) AS decided_win_rate_pct,
  ROUND(100.0 * COUNT(*) FILTER (WHERE f.qualified_flag) / NULLIF(COUNT(*), 0), 1) AS qualified_rate_pct,
  COALESCE(SUM(f.revenue_inr), 0) AS revenue_inr,
  (COUNT(*) >= (SELECT comparison_min_n FROM ops.gate_values)) AS sufficient_n
FROM mart.fact_lead f JOIN mart.dim_channel c USING (channel_key)
GROUP BY c.channel_code, c.channel_group;

DROP VIEW IF EXISTS mart.v_funnel_by_service CASCADE;
CREATE VIEW mart.v_funnel_by_service AS
SELECT s.service_code, s.service_family,
  COUNT(*) AS leads,
  COUNT(*) FILTER (WHERE f.qualified_flag) AS qualified,
  COUNT(*) FILTER (WHERE f.proposal_sent_date IS NOT NULL) AS proposals,
  COUNT(*) FILTER (WHERE f.outcome = 'won') AS won,
  COUNT(*) FILTER (WHERE f.outcome = 'lost') AS lost,
  ROUND(100.0 * COUNT(*) FILTER (WHERE f.outcome = 'won') / NULLIF(COUNT(*), 0), 1) AS win_rate_pct,
  ROUND(100.0 * COUNT(*) FILTER (WHERE f.outcome = 'won') / NULLIF(COUNT(*) FILTER (WHERE f.is_decided), 0), 1) AS decided_win_rate_pct,
  ROUND(100.0 * COUNT(*) FILTER (WHERE f.qualified_flag) / NULLIF(COUNT(*), 0), 1) AS qualified_rate_pct,
  COALESCE(SUM(f.revenue_inr), 0) AS revenue_inr,
  (COUNT(*) >= (SELECT comparison_min_n FROM ops.gate_values)) AS sufficient_n
FROM mart.fact_lead f JOIN mart.dim_service s USING (service_key)
GROUP BY s.service_code, s.service_family;

DROP VIEW IF EXISTS mart.v_funnel_by_client_type CASCADE;
CREATE VIEW mart.v_funnel_by_client_type AS
SELECT COALESCE(f.client_type, 'unknown') AS client_type,
  COUNT(*) AS leads,
  COUNT(*) FILTER (WHERE f.qualified_flag) AS qualified,
  COUNT(*) FILTER (WHERE f.proposal_sent_date IS NOT NULL) AS proposals,
  COUNT(*) FILTER (WHERE f.outcome = 'won') AS won,
  COUNT(*) FILTER (WHERE f.outcome = 'lost') AS lost,
  ROUND(100.0 * COUNT(*) FILTER (WHERE f.outcome = 'won') / NULLIF(COUNT(*), 0), 1) AS win_rate_pct,
  ROUND(100.0 * COUNT(*) FILTER (WHERE f.outcome = 'won') / NULLIF(COUNT(*) FILTER (WHERE f.is_decided), 0), 1) AS decided_win_rate_pct,
  ROUND(100.0 * COUNT(*) FILTER (WHERE f.qualified_flag) / NULLIF(COUNT(*), 0), 1) AS qualified_rate_pct,
  COALESCE(SUM(f.revenue_inr), 0) AS revenue_inr,
  (COUNT(*) >= (SELECT comparison_min_n FROM ops.gate_values)) AS sufficient_n
FROM mart.fact_lead f
GROUP BY COALESCE(f.client_type, 'unknown');

DROP VIEW IF EXISTS mart.v_funnel_by_region CASCADE;
CREATE VIEW mart.v_funnel_by_region AS
SELECT COALESCE(f.region, 'unknown') AS region,
  COUNT(*) AS leads,
  COUNT(*) FILTER (WHERE f.qualified_flag) AS qualified,
  COUNT(*) FILTER (WHERE f.proposal_sent_date IS NOT NULL) AS proposals,
  COUNT(*) FILTER (WHERE f.outcome = 'won') AS won,
  COUNT(*) FILTER (WHERE f.outcome = 'lost') AS lost,
  ROUND(100.0 * COUNT(*) FILTER (WHERE f.outcome = 'won') / NULLIF(COUNT(*), 0), 1) AS win_rate_pct,
  ROUND(100.0 * COUNT(*) FILTER (WHERE f.outcome = 'won') / NULLIF(COUNT(*) FILTER (WHERE f.is_decided), 0), 1) AS decided_win_rate_pct,
  ROUND(100.0 * COUNT(*) FILTER (WHERE f.qualified_flag) / NULLIF(COUNT(*), 0), 1) AS qualified_rate_pct,
  COALESCE(SUM(f.revenue_inr), 0) AS revenue_inr,
  (COUNT(*) >= (SELECT comparison_min_n FROM ops.gate_values)) AS sufficient_n
FROM mart.fact_lead f
GROUP BY COALESCE(f.region, 'unknown');

-- Step-to-step conversion. entered_from = leads that reached stage_from; reached_to = those that ALSO reached stage_to.
DROP VIEW IF EXISTS mart.v_stage_conversion CASCADE;
CREATE VIEW mart.v_stage_conversion AS
WITH pairs (stage_from, stage_to, ord) AS (
  VALUES ('lead', 'qualified', 1), ('qualified', 'proposal', 2), ('proposal', 'won', 3)
)
SELECT p.stage_from, p.stage_to,
  COUNT(a.lead_id) AS entered_from,
  COUNT(b.lead_id) AS reached_to,
  ROUND(100.0 * COUNT(b.lead_id) / NULLIF(COUNT(a.lead_id), 0), 1) AS conversion_pct,
  COUNT(a.lead_id) - COUNT(b.lead_id) AS drop_off_count
FROM pairs p
LEFT JOIN mart.fact_lead_stage a ON a.stage = p.stage_from
LEFT JOIN mart.fact_lead_stage b ON b.stage = p.stage_to AND b.lead_id = a.lead_id
GROUP BY p.stage_from, p.stage_to, p.ord
ORDER BY p.ord;

-- Cohort basis: a lead is counted in the month it was CREATED, and so is its revenue.
DROP VIEW IF EXISTS mart.v_monthly_pipeline CASCADE;
CREATE VIEW mart.v_monthly_pipeline AS
WITH bounds AS (
  SELECT date_trunc('month', MIN(created_date))::date AS first_month,
         date_trunc('month', MAX(created_date))::date AS last_month
  FROM mart.fact_lead
),
months AS (
  SELECT g.m::date AS month FROM bounds, generate_series(bounds.first_month, bounds.last_month, interval '1 month') AS g(m)
),
agg AS (
  SELECT date_trunc('month', created_date)::date AS month,
         COUNT(*) AS leads,
         COUNT(*) FILTER (WHERE qualified_flag) AS qualified,
         COUNT(*) FILTER (WHERE outcome = 'won') AS won,
         COALESCE(SUM(revenue_inr), 0) AS revenue_inr
  FROM mart.fact_lead GROUP BY 1
)
SELECT m.month,
  COALESCE(a.leads, 0)     AS leads,
  COALESCE(a.qualified, 0) AS qualified,
  COALESCE(a.won, 0)       AS won,
  COALESCE(a.revenue_inr, 0) AS revenue_inr,
  COALESCE(a.leads, 0) - LAG(COALESCE(a.leads, 0)) OVER (ORDER BY m.month) AS leads_mom_delta,
  ROUND(AVG(COALESCE(a.leads, 0)) OVER (ORDER BY m.month ROWS BETWEEN 2 PRECEDING AND CURRENT ROW), 1) AS leads_3m_avg,
  SUM(COALESCE(a.leads, 0)) OVER (ORDER BY m.month)        AS cum_leads,
  SUM(COALESCE(a.revenue_inr, 0)) OVER (ORDER BY m.month)  AS cum_revenue_inr
FROM months m LEFT JOIN agg a USING (month);

-- Median days between steps, for WON leads only.
DROP VIEW IF EXISTS mart.v_cycle_time CASCADE;
CREATE VIEW mart.v_cycle_time AS
SELECT c.channel_code, s.service_code,
  ROUND((percentile_cont(0.5) WITHIN GROUP (ORDER BY f.days_to_qualify))::numeric, 1)  AS median_days_to_qualify,
  ROUND((percentile_cont(0.5) WITHIN GROUP (ORDER BY f.days_to_proposal))::numeric, 1) AS median_days_to_proposal,
  ROUND((percentile_cont(0.5) WITHIN GROUP (ORDER BY f.days_to_close))::numeric, 1)    AS median_days_to_close,
  COUNT(*) AS n_won
FROM mart.fact_lead f
JOIN mart.dim_channel c USING (channel_key)
JOIN mart.dim_service s USING (service_key)
WHERE f.outcome = 'won'
GROUP BY c.channel_code, s.service_code;

-- Cost columns are empty (NULL) when no cost at all was recorded for the channel: unknown is not zero.
-- A new-client win is the first won lead of a client.
DROP VIEW IF EXISTS mart.v_channel_scorecard CASCADE;
CREATE VIEW mart.v_channel_scorecard AS
WITH first_win AS (
  SELECT lead_id, ROW_NUMBER() OVER (PARTITION BY client_key ORDER BY outcome_date, lead_id) AS rk
  FROM mart.fact_lead WHERE outcome = 'won' AND client_key IS NOT NULL
),
base AS (
  SELECT f.*, c.channel_code, (w.rk = 1) AS is_new_client_win
  FROM mart.fact_lead f
  JOIN mart.dim_channel c USING (channel_key)
  LEFT JOIN first_win w USING (lead_id)
)
SELECT channel_code,
  COUNT(*) AS leads,
  COUNT(*) FILTER (WHERE outcome = 'won') AS won,
  ROUND(100.0 * COUNT(*) FILTER (WHERE outcome = 'won') / NULLIF(COUNT(*), 0), 1) AS win_rate_pct,
  COALESCE(SUM(revenue_inr), 0) AS revenue_inr,
  ROUND(SUM(revenue_inr) FILTER (WHERE outcome = 'won') / NULLIF(COUNT(*) FILTER (WHERE outcome = 'won'), 0), 2) AS avg_deal_value_inr,
  ROUND(SUM(revenue_inr) / NULLIF(COUNT(*), 0), 2) AS revenue_per_lead_inr,
  COALESCE(SUM(acquisition_effort_hours), 0) AS effort_hours,
  SUM(acquisition_cost_proxy_inr) AS acquisition_cost_proxy_inr,
  ROUND(NULLIF(SUM(acquisition_cost_proxy_inr), 0) / NULLIF(COUNT(*) FILTER (WHERE outcome = 'won'), 0), 2) AS cost_per_won_inr,
  ROUND(NULLIF(SUM(acquisition_cost_proxy_inr), 0) / NULLIF(COUNT(*) FILTER (WHERE is_new_client_win), 0), 2) AS cac_new_client_inr,
  ROUND(NULLIF(SUM(acquisition_cost_proxy_inr), 0) / NULLIF(COUNT(*) FILTER (WHERE qualified_flag), 0), 2) AS cost_per_qualified_lead_inr,
  ROUND(SUM(revenue_inr) / NULLIF(SUM(acquisition_cost_proxy_inr), 0), 2) AS revenue_to_cost_ratio,
  (COUNT(*) >= (SELECT comparison_min_n FROM ops.gate_values)) AS sufficient_n
FROM base
GROUP BY channel_code;

DROP VIEW IF EXISTS mart.v_lost_reasons CASCADE;
CREATE VIEW mart.v_lost_reasons AS
SELECT c.channel_code, COALESCE(f.lost_reason, 'unspecified') AS lost_reason, COUNT(*) AS n
FROM mart.fact_lead f JOIN mart.dim_channel c USING (channel_key)
WHERE f.outcome = 'lost'
GROUP BY c.channel_code, COALESCE(f.lost_reason, 'unspecified');

-- Won within 30/60/90 days of creation, per monthly cohort. Censoring guard: a window is shown only when the
-- whole cohort has had the full time (month end + N days has passed), otherwise it is empty (NULL), not a low number.
-- The "as of" date comes from the data (never today's date).
DROP VIEW IF EXISTS mart.v_cohort_win_rate CASCADE;
CREATE VIEW mart.v_cohort_win_rate AS
WITH ref AS (
  SELECT GREATEST(
    (SELECT MAX(created_date) FROM mart.fact_lead),
    (SELECT MAX(outcome_date) FROM mart.fact_lead),
    (SELECT MAX(start_date) FROM mart.fact_project)
  ) AS as_of
),
agg AS (
  SELECT date_trunc('month', created_date)::date AS cohort_month,
         COUNT(*) AS leads,
         COUNT(*) FILTER (WHERE outcome = 'won' AND days_to_close <= 30) AS w30,
         COUNT(*) FILTER (WHERE outcome = 'won' AND days_to_close <= 60) AS w60,
         COUNT(*) FILTER (WHERE outcome = 'won' AND days_to_close <= 90) AS w90
  FROM mart.fact_lead GROUP BY 1
)
SELECT a.cohort_month, a.leads,
  CASE WHEN r.as_of >= ((a.cohort_month + interval '1 month')::date - 1) + 30 THEN a.w30 END AS won_30d,
  CASE WHEN r.as_of >= ((a.cohort_month + interval '1 month')::date - 1) + 60 THEN a.w60 END AS won_60d,
  CASE WHEN r.as_of >= ((a.cohort_month + interval '1 month')::date - 1) + 90 THEN a.w90 END AS won_90d
FROM agg a CROSS JOIN ref r;
