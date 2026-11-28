-- Data-quality checks on the Auxen data (blueprint DQ-01 to DQ-19). Run by the dq step after build-marts.
-- One query: one row per check. ids = the records that fail; the check passes when the list is empty.
-- severity: error stops the build, warn needs an explanation in docs/assumptions.md, info is only a note.
-- Keep the percent sign out of this file (the runner passes it to the database as it is).
WITH c (check_id, severity, description, ids, extra) AS (

  SELECT 'DQ-01', 'error', 'duplicate ids', ARRAY(
    SELECT 'lead ' || lead_id FROM raw.auxen_leads GROUP BY lead_id HAVING COUNT(*) > 1
    UNION ALL SELECT 'project ' || project_id FROM raw.auxen_projects GROUP BY project_id HAVING COUNT(*) > 1
    UNION ALL SELECT 'cost row ' || project_id FROM raw.auxen_project_costs GROUP BY project_id HAVING COUNT(*) > 1
    UNION ALL SELECT 'post ' || post_id FROM raw.auxen_posts GROUP BY post_id HAVING COUNT(*) > 1), NULL

  UNION ALL SELECT 'DQ-02', 'error', 'value outside the allowed menu',
    {{DQ02_IDS}}, NULL

  UNION ALL SELECT 'DQ-03', 'error', 'won or lost lead without outcome_date', ARRAY(
    SELECT lead_id FROM raw.auxen_leads WHERE outcome IN ('won', 'lost') AND outcome_date IS NULL ORDER BY lead_id), NULL

  UNION ALL SELECT 'DQ-04', 'error', 'dates in the wrong order', ARRAY(
    SELECT lead_id || ' outcome_date before created_date' FROM raw.auxen_leads WHERE outcome_date < created_date
    UNION ALL SELECT lead_id || ' qualified_date before created_date' FROM raw.auxen_leads WHERE qualified_date < created_date
    UNION ALL SELECT lead_id || ' proposal_sent_date before created_date' FROM raw.auxen_leads WHERE proposal_sent_date < created_date
    UNION ALL SELECT lead_id || ' first_response_date before created_date' FROM raw.auxen_leads WHERE first_response_date < created_date
    UNION ALL SELECT project_id || ' delivery_date before start_date' FROM raw.auxen_projects WHERE delivery_date < start_date), NULL

  UNION ALL SELECT 'DQ-05', 'error', 'qualified lead without qualified_date', ARRAY(
    SELECT lead_id FROM raw.auxen_leads WHERE qualified_flag AND qualified_date IS NULL ORDER BY lead_id), NULL

  UNION ALL SELECT 'DQ-06', 'warn', 'proposal sent but lead never marked qualified', ARRAY(
    SELECT lead_id FROM raw.auxen_leads WHERE proposal_sent_date IS NOT NULL AND NOT qualified_flag ORDER BY lead_id), NULL

  UNION ALL SELECT 'DQ-07', 'error', 'won lead without a project', ARRAY(
    SELECT l.lead_id FROM raw.auxen_leads l
    WHERE l.outcome = 'won' AND NOT EXISTS (SELECT 1 FROM raw.auxen_projects p WHERE p.lead_id = l.lead_id)
    ORDER BY l.lead_id), NULL

  UNION ALL SELECT 'DQ-08', 'warn', 'project revenue is zero or negative', ARRAY(
    SELECT project_id FROM raw.auxen_projects WHERE revenue_inr <= 0 ORDER BY project_id), NULL

  UNION ALL SELECT 'DQ-09', 'warn', 'delivered project without actual_hours', ARRAY(
    SELECT project_id FROM raw.auxen_projects
    WHERE delivery_date IS NOT NULL AND delivery_date <= CURRENT_DATE AND actual_hours IS NULL ORDER BY project_id), NULL

  UNION ALL SELECT 'DQ-10', 'error', 'id that points to a record which does not exist', ARRAY(
    SELECT 'project ' || p.project_id || ' lead ' || p.lead_id FROM raw.auxen_projects p
    WHERE p.lead_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM raw.auxen_leads l WHERE l.lead_id = p.lead_id)
    UNION ALL SELECT 'cost row ' || c.project_id FROM raw.auxen_project_costs c
    WHERE NOT EXISTS (SELECT 1 FROM raw.auxen_projects p WHERE p.project_id = c.project_id)), NULL

  UNION ALL SELECT 'DQ-11', 'warn', 'post older than 7 days with missing metrics', ARRAY(
    SELECT post_id FROM raw.auxen_posts
    WHERE publish_datetime < CURRENT_DATE - 7
      AND (reach IS NULL OR likes IS NULL OR comments IS NULL OR saves IS NULL OR shares IS NULL)
    ORDER BY post_id), NULL

  UNION ALL SELECT 'DQ-12', 'error', 'saves plus shares is more than reach', ARRAY(
    SELECT post_id FROM raw.auxen_posts WHERE COALESCE(saves, 0) + COALESCE(shares, 0) > reach ORDER BY post_id), NULL

  UNION ALL SELECT 'DQ-13', 'warn', 'experiment post without variant A or B', ARRAY(
    SELECT post_id FROM raw.auxen_posts
    WHERE experiment_id IS NOT NULL AND COALESCE(style_variant, 'none') = 'none' ORDER BY post_id), NULL

  UNION ALL SELECT 'DQ-14', 'info', 'project with no cost row (costs unknown, not zero)', ARRAY(
    SELECT p.project_id FROM raw.auxen_projects p
    WHERE NOT EXISTS (SELECT 1 FROM raw.auxen_project_costs c WHERE c.project_id = p.project_id)
    ORDER BY p.project_id), NULL

  UNION ALL SELECT 'DQ-15', 'warn', 'cost row with every cost field empty', ARRAY(
    SELECT project_id FROM raw.auxen_project_costs
    WHERE software_cost_inr IS NULL AND hosting_cost_inr IS NULL AND api_cost_inr IS NULL
      AND contractor_cost_inr IS NULL AND misc_cost_inr IS NULL
    ORDER BY project_id), NULL

  UNION ALL SELECT 'DQ-18', 'warn', 'stale data (newest lead is over 14 days old)', ARRAY(
    SELECT 'newest lead is ' || (CURRENT_DATE - MAX(created_date)) || ' days old' FROM raw.auxen_leads
    HAVING CURRENT_DATE - MAX(created_date) > 14), NULL

  UNION ALL SELECT 'DQ-19', 'info', 'project cost is above its revenue (negative gross profit)', ARRAY(
    SELECT project_id FROM mart.fact_project WHERE gross_profit_inr < 0 ORDER BY project_id), NULL
)
SELECT check_id, severity, description, cardinality(ids) AS failing_rows,
  CASE WHEN cardinality(ids) > 0
    THEN array_to_string(ids[1:5], ', ') || CASE WHEN cardinality(ids) > 5 THEN ', ...' ELSE '' END
         || COALESCE(' - ' || extra, '')
  END AS detail
FROM c
ORDER BY check_id;
