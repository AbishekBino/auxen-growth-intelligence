-- Auxen client dimension and fact tables. Rebuilt in full on every build-marts run.
-- Unknown stays unknown: a project with no cost row has NULL profit, never zero cost.

-- One row per client code seen in leads or projects. Keys are numbered in client_id order, so a rebuild gives the same keys.
DROP TABLE IF EXISTS mart.dim_client CASCADE;
CREATE TABLE mart.dim_client AS
WITH ids AS (
  SELECT client_id FROM raw.auxen_projects WHERE client_id IS NOT NULL
  UNION
  SELECT client_id FROM raw.auxen_leads WHERE client_id IS NOT NULL
),
won AS (
  SELECT client_id, MIN(outcome_date) AS first_won
  FROM raw.auxen_leads WHERE outcome = 'won' AND client_id IS NOT NULL GROUP BY client_id
),
proj AS (
  SELECT client_id, COUNT(*) AS projects_count, SUM(revenue_inr) AS total_revenue_inr, MIN(start_date) AS first_start
  FROM raw.auxen_projects WHERE client_id IS NOT NULL GROUP BY client_id
)
SELECT
  (ROW_NUMBER() OVER (ORDER BY i.client_id))::int AS client_key,
  i.client_id,
  COALESCE(w.first_won, p.first_start)            AS first_won_date,
  COALESCE(p.projects_count, 0)::int              AS projects_count,
  COALESCE(p.total_revenue_inr, 0)                AS total_revenue_inr,
  (COALESCE(p.projects_count, 0) > 1)             AS is_repeat
FROM ids i
LEFT JOIN won w USING (client_id)
LEFT JOIN proj p USING (client_id);
ALTER TABLE mart.dim_client ADD PRIMARY KEY (client_key);

-- Grain: one lead.
DROP TABLE IF EXISTS mart.fact_lead CASCADE;
CREATE TABLE mart.fact_lead AS
SELECT
  s.lead_id,
  s.created_date,
  to_char(s.created_date, 'YYYYMMDD')::int AS created_date_key,
  ch.channel_key,
  sv.service_key,
  cl.client_key,
  s.lead_type, s.client_type, s.region, s.source_detail, s.utm_campaign,
  s.first_response_date, s.qualified_flag, s.qualified_date, s.proposal_sent_date,
  s.quote_value_inr, s.outcome, s.outcome_date,
  to_char(s.outcome_date, 'YYYYMMDD')::int AS outcome_date_key,
  s.lost_reason, s.acquisition_effort_hours, s.ad_spend_inr,
  s.days_to_qualify, s.days_to_proposal, s.days_to_close, s.is_decided,
  (s.acquisition_effort_hours IS NOT NULL) AS effort_hours_recorded,
  ROUND(COALESCE(s.acquisition_effort_hours, 0) * mp.hourly_rate_inr + COALESCE(s.ad_spend_inr, 0), 2) AS acquisition_cost_proxy_inr,
  COALESCE(pr.revenue_inr, 0) AS revenue_inr   -- cohort basis: revenue of the projects linked to this lead
FROM staging.stg_leads s
LEFT JOIN mart.dim_channel ch ON ch.channel_code = s.source
LEFT JOIN mart.dim_service sv ON sv.service_code = s.service_interest
LEFT JOIN mart.dim_client cl ON cl.client_id = s.client_id
LEFT JOIN (
  SELECT lead_id, SUM(revenue_inr) AS revenue_inr FROM raw.auxen_projects WHERE lead_id IS NOT NULL GROUP BY lead_id
) pr ON pr.lead_id = s.lead_id
CROSS JOIN mart.model_params mp;
ALTER TABLE mart.fact_lead ADD PRIMARY KEY (lead_id);
ALTER TABLE mart.fact_lead ALTER COLUMN channel_key SET NOT NULL;   -- fails loudly if a source is missing from channels.yaml
ALTER TABLE mart.fact_lead ALTER COLUMN service_key SET NOT NULL;

-- Grain: one lead x one stage it reached (lost is stage_order 9).
DROP TABLE IF EXISTS mart.fact_lead_stage CASCADE;
CREATE TABLE mart.fact_lead_stage AS
SELECT lead_id, 'lead'::text AS stage, 1 AS stage_order, created_date AS entered_date FROM raw.auxen_leads
UNION ALL
SELECT lead_id, 'qualified', 2, qualified_date FROM raw.auxen_leads WHERE qualified_flag
UNION ALL
SELECT lead_id, 'proposal', 3, proposal_sent_date FROM raw.auxen_leads WHERE proposal_sent_date IS NOT NULL
UNION ALL
SELECT lead_id, 'won', 4, outcome_date FROM raw.auxen_leads WHERE outcome = 'won'
UNION ALL
SELECT lead_id, 'lost', 9, outcome_date FROM raw.auxen_leads WHERE outcome = 'lost';
ALTER TABLE mart.fact_lead_stage ADD PRIMARY KEY (lead_id, stage);

-- Grain: one project.
DROP TABLE IF EXISTS mart.fact_project CASCADE;
CREATE TABLE mart.fact_project AS
SELECT
  p.project_id,
  p.lead_id,
  cl.client_key,
  COALESCE(sv.service_key, (SELECT service_key FROM mart.dim_service WHERE service_code = 'other')) AS service_key,
  p.service_type,
  p.start_date,
  to_char(p.start_date, 'YYYYMMDD')::int    AS start_date_key,    -- booked revenue is grouped by this date
  p.delivery_date,
  to_char(p.delivery_date, 'YYYYMMDD')::int AS delivery_date_key,
  p.days_to_deliver,
  p.revenue_inr, p.payment_status, p.estimated_hours, p.actual_hours, p.repeat_client,
  ROUND(p.revenue_inr / NULLIF(p.actual_hours, 0), 2)                                      AS effective_hourly_rate_inr,
  ROUND(100.0 * (p.actual_hours - p.estimated_hours) / NULLIF(p.estimated_hours, 0), 1)    AS hours_error_pct,
  COALESCE(c.costs_recorded, false)                                                        AS costs_recorded,
  c.total_direct_cost_inr,
  (p.revenue_inr - c.total_direct_cost_inr)                                                AS gross_profit_inr,
  ROUND(100.0 * (p.revenue_inr - c.total_direct_cost_inr) / NULLIF(p.revenue_inr, 0), 1)   AS gross_margin_pct,
  ROUND(100.0 * (p.revenue_inr - c.total_direct_cost_inr) / NULLIF(c.total_direct_cost_inr, 0), 1) AS roi_pct,
  ROUND(p.actual_hours * mp.hourly_rate_inr, 2)                                            AS labour_cost_proxy_inr,
  ROUND(p.revenue_inr - c.total_direct_cost_inr - p.actual_hours * mp.hourly_rate_inr, 2)  AS profit_after_labour_inr
FROM staging.stg_projects p
LEFT JOIN staging.stg_project_costs c USING (project_id)
LEFT JOIN mart.dim_service sv ON sv.service_code = p.service_code_normalised
LEFT JOIN mart.dim_client cl ON cl.client_id = p.client_id
CROSS JOIN mart.model_params mp;
ALTER TABLE mart.fact_project ADD PRIMARY KEY (project_id);
ALTER TABLE mart.fact_project ALTER COLUMN service_key SET NOT NULL;

-- Grain: one Instagram post. Rates are fractions of reach (0.05 means 5 percent).
DROP TABLE IF EXISTS mart.fact_post CASCADE;
CREATE TABLE mart.fact_post AS
SELECT
  s.post_id,
  s.publish_datetime,
  to_char(s.publish_date, 'YYYYMMDD')::int AS publish_date_key,
  s.format, s.style_variant, s.experiment_id, s.topic, s.cta_type, s.has_offer, s.instagram_media_id,
  s.reach, s.likes, s.comments, s.saves, s.shares, s.profile_visits,
  CASE WHEN s.saves IS NULL AND s.shares IS NULL THEN NULL
       ELSE ROUND((COALESCE(s.saves, 0) + COALESCE(s.shares, 0))::numeric / NULLIF(s.reach, 0), 4) END AS save_share_rate,
  ROUND(s.likes::numeric / NULLIF(s.reach, 0), 4)    AS like_rate,
  ROUND(s.comments::numeric / NULLIF(s.reach, 0), 4) AS comment_rate
FROM staging.stg_posts s;
ALTER TABLE mart.fact_post ADD PRIMARY KEY (post_id);