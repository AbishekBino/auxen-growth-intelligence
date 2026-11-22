-- Staging views for the Auxen data: tidy text, add day counts. They hold no data of their own.

DROP VIEW IF EXISTS staging.stg_leads CASCADE;
CREATE VIEW staging.stg_leads AS
SELECT
  l.lead_id,
  l.client_id,
  l.created_date,
  lower(trim(l.source))                       AS source,
  c.channel_group,
  nullif(trim(l.source_detail), '')           AS source_detail,
  nullif(trim(l.utm_campaign), '')            AS utm_campaign,
  lower(trim(l.lead_type))                    AS lead_type,
  lower(trim(l.service_interest))             AS service_interest,
  nullif(lower(trim(l.client_type)), '')      AS client_type,
  nullif(trim(l.region), '')                  AS region,
  l.first_response_date,
  l.qualified_flag,
  l.qualified_date,
  l.proposal_sent_date,
  l.quote_value_inr,
  lower(trim(l.outcome))                      AS outcome,
  l.outcome_date,
  nullif(lower(trim(l.lost_reason)), '')      AS lost_reason,
  l.acquisition_effort_hours,
  l.ad_spend_inr,
  (l.qualified_date - l.created_date)         AS days_to_qualify,
  (l.proposal_sent_date - l.created_date)     AS days_to_proposal,
  (l.outcome_date - l.created_date)           AS days_to_close,
  (lower(trim(l.outcome)) IN ('won', 'lost')) AS is_decided
FROM raw.auxen_leads l
LEFT JOIN mart.dim_channel c ON c.channel_code = lower(trim(l.source));

DROP VIEW IF EXISTS staging.stg_projects CASCADE;
CREATE VIEW staging.stg_projects AS
SELECT
  p.project_id,
  p.lead_id,
  p.client_id,
  trim(p.service_type)                                              AS service_type,
  regexp_replace(lower(trim(p.service_type)), '[^a-z0-9]+', '_', 'g') AS service_code_normalised,
  p.start_date,
  p.delivery_date,
  (p.delivery_date - p.start_date)                                  AS days_to_deliver,
  p.revenue_inr,
  p.payment_status,
  p.estimated_hours,
  p.actual_hours,
  p.repeat_client
FROM raw.auxen_projects p;

DROP VIEW IF EXISTS staging.stg_project_costs CASCADE;
CREATE VIEW staging.stg_project_costs AS
SELECT
  c.project_id,
  c.software_cost_inr, c.hosting_cost_inr, c.api_cost_inr, c.contractor_cost_inr, c.misc_cost_inr,
  (c.software_cost_inr IS NOT NULL OR c.hosting_cost_inr IS NOT NULL OR c.api_cost_inr IS NOT NULL
   OR c.contractor_cost_inr IS NOT NULL OR c.misc_cost_inr IS NOT NULL) AS costs_recorded,
  CASE WHEN c.software_cost_inr IS NOT NULL OR c.hosting_cost_inr IS NOT NULL OR c.api_cost_inr IS NOT NULL
         OR c.contractor_cost_inr IS NOT NULL OR c.misc_cost_inr IS NOT NULL
       THEN COALESCE(c.software_cost_inr, 0) + COALESCE(c.hosting_cost_inr, 0) + COALESCE(c.api_cost_inr, 0)
          + COALESCE(c.contractor_cost_inr, 0) + COALESCE(c.misc_cost_inr, 0)
  END AS total_direct_cost_inr
FROM raw.auxen_project_costs c;

DROP VIEW IF EXISTS staging.stg_posts CASCADE;
CREATE VIEW staging.stg_posts AS
SELECT
  p.post_id,
  p.publish_datetime,
  p.publish_datetime::date                   AS publish_date,
  lower(trim(p.format))                      AS format,
  p.style_variant,
  p.experiment_id,
  nullif(trim(p.topic), '')                  AS topic,
  nullif(lower(trim(p.cta_type)), '')        AS cta_type,
  p.has_offer,
  p.instagram_media_id,
  p.reach, p.likes, p.comments, p.saves, p.shares, p.profile_visits
FROM raw.auxen_posts p;