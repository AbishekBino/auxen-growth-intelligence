-- Instagram content views. They show ASSOCIATION only, never cause and effect.
-- Rates are fractions of reach (0.05 means 5 percent).

DROP VIEW IF EXISTS mart.v_content_performance CASCADE;
CREATE VIEW mart.v_content_performance AS
SELECT p.format,
  COUNT(*) AS posts,
  ROUND(AVG(p.reach), 1) AS avg_reach,
  ROUND(AVG(p.like_rate), 4) AS avg_like_rate,
  ROUND(AVG(p.comment_rate), 4) AS avg_comment_rate,
  ROUND(AVG(p.save_share_rate), 4) AS avg_save_share_rate,
  COALESCE(SUM(p.profile_visits), 0) AS profile_visits_total,
  (COUNT(*) >= (SELECT comparison_min_n FROM ops.gate_values)) AS sufficient_n
FROM mart.fact_post p
GROUP BY p.format;

-- For each post: Instagram-sourced leads created in the 7 days from its publish date. Windows of nearby posts
-- overlap, so one lead can appear under several posts. A lead near a post is not proof the post caused it.
DROP VIEW IF EXISTS mart.v_post_to_lead_link CASCADE;
CREATE VIEW mart.v_post_to_lead_link AS
SELECT p.post_id,
  p.publish_datetime::date AS publish_date,
  p.format, p.reach,
  COUNT(l.lead_id) AS instagram_leads_7d,
  COUNT(l.lead_id) FILTER (WHERE l.outcome = 'won') AS won_leads_7d
FROM mart.fact_post p
LEFT JOIN mart.fact_lead l
  ON l.created_date >= p.publish_datetime::date
 AND l.created_date <  p.publish_datetime::date + 7
 AND l.channel_key IN (SELECT channel_key FROM mart.dim_channel WHERE channel_code IN ('instagram_organic', 'instagram_dm'))
GROUP BY p.post_id, p.publish_datetime, p.format, p.reach;
