-- Reconciliation checks R-01 to R-05 and R-09 (Auxen side): proof that totals agree from step to step.
-- Keep the percent sign out of this file.
WITH c (check_id, severity, description, ids, extra) AS (

  SELECT 'R-01', 'error', 'file rows do not equal inserted + updated + unchanged + rejected', ARRAY(
    SELECT file_name FROM ops.file_load_log
    WHERE rows_in_file <> rows_inserted + rows_updated + rows_unchanged + rows_rejected ORDER BY file_name), NULL

  UNION ALL SELECT 'R-02', 'error', 'raw leads and fact_lead have different row counts', ARRAY(
    SELECT 'raw ' || a || ' vs fact ' || b
    FROM (SELECT (SELECT COUNT(*) FROM raw.auxen_leads) AS a, (SELECT COUNT(*) FROM mart.fact_lead) AS b) x
    WHERE a <> b), NULL

  UNION ALL SELECT 'R-03', 'error', 'project revenue differs between raw and fact_project', ARRAY(
    SELECT 'raw ' || a || ' vs fact ' || b
    FROM (SELECT (SELECT COALESCE(SUM(revenue_inr), 0) FROM raw.auxen_projects) AS a,
                 (SELECT COALESCE(SUM(revenue_inr), 0) FROM mart.fact_project) AS b) x
    WHERE a <> b), NULL

  UNION ALL SELECT 'R-04', 'error', 'fact_lead revenue differs from the revenue of projects linked to leads', ARRAY(
    SELECT 'fact_lead ' || a || ' vs linked projects ' || b
    FROM (SELECT (SELECT COALESCE(SUM(revenue_inr), 0) FROM mart.fact_lead) AS a,
                 (SELECT COALESCE(SUM(revenue_inr), 0) FROM raw.auxen_projects
                   WHERE lead_id IN (SELECT lead_id FROM raw.auxen_leads)) AS b) x
    WHERE a <> b), NULL

  UNION ALL SELECT 'R-04b', 'info', 'projects with no lead (booked revenue only, not in lead revenue)', ARRAY(
    SELECT project_id FROM raw.auxen_projects WHERE lead_id IS NULL ORDER BY project_id),
    (SELECT 'revenue ' || COALESCE(SUM(revenue_inr), 0) FROM raw.auxen_projects WHERE lead_id IS NULL)

  UNION ALL SELECT 'R-05', 'error', 'more qualified or proposal leads than leads', ARRAY(
    SELECT 'leads ' || l || ', qualified ' || q || ', proposal ' || p
    FROM (SELECT COUNT(*) AS l, COUNT(*) FILTER (WHERE qualified_flag) AS q,
                 COUNT(*) FILTER (WHERE proposal_sent_date IS NOT NULL) AS p FROM raw.auxen_leads) x
    WHERE q > l OR p > l), NULL

  UNION ALL SELECT 'R-05b', 'warn', 'funnel not monotonic: fewer proposals or qualified leads than later stages', ARRAY(
    SELECT 'leads ' || l || ', qualified ' || q || ', proposal ' || p || ', won ' || w
    FROM (SELECT COUNT(*) AS l, COUNT(*) FILTER (WHERE qualified_flag) AS q,
                 COUNT(*) FILTER (WHERE proposal_sent_date IS NOT NULL) AS p,
                 COUNT(*) FILTER (WHERE outcome = 'won') AS w FROM raw.auxen_leads) x
    WHERE w > p OR p > q), NULL

  UNION ALL SELECT 'R-09', 'error', 'mart key that points to a missing dimension row or date', ARRAY(
    SELECT 'fact_lead.channel_key ' || f.lead_id FROM mart.fact_lead f
      WHERE NOT EXISTS (SELECT 1 FROM mart.dim_channel d WHERE d.channel_key = f.channel_key)
    UNION ALL SELECT 'fact_lead.service_key ' || f.lead_id FROM mart.fact_lead f
      WHERE NOT EXISTS (SELECT 1 FROM mart.dim_service d WHERE d.service_key = f.service_key)
    UNION ALL SELECT 'fact_lead.client_key ' || f.lead_id FROM mart.fact_lead f
      WHERE f.client_key IS NOT NULL AND NOT EXISTS (SELECT 1 FROM mart.dim_client d WHERE d.client_key = f.client_key)
    UNION ALL SELECT 'fact_lead.created_date_key ' || f.lead_id FROM mart.fact_lead f
      WHERE NOT EXISTS (SELECT 1 FROM mart.dim_date d WHERE d.date_key = f.created_date_key)
    UNION ALL SELECT 'fact_lead.outcome_date_key ' || f.lead_id FROM mart.fact_lead f
      WHERE f.outcome_date_key IS NOT NULL AND NOT EXISTS (SELECT 1 FROM mart.dim_date d WHERE d.date_key = f.outcome_date_key)
    UNION ALL SELECT 'fact_project.service_key ' || f.project_id FROM mart.fact_project f
      WHERE NOT EXISTS (SELECT 1 FROM mart.dim_service d WHERE d.service_key = f.service_key)
    UNION ALL SELECT 'fact_project.client_key ' || f.project_id FROM mart.fact_project f
      WHERE f.client_key IS NOT NULL AND NOT EXISTS (SELECT 1 FROM mart.dim_client d WHERE d.client_key = f.client_key)
    UNION ALL SELECT 'fact_project.start_date_key ' || f.project_id FROM mart.fact_project f
      WHERE f.start_date_key IS NOT NULL AND NOT EXISTS (SELECT 1 FROM mart.dim_date d WHERE d.date_key = f.start_date_key)
    UNION ALL SELECT 'fact_project.delivery_date_key ' || f.project_id FROM mart.fact_project f
      WHERE f.delivery_date_key IS NOT NULL AND NOT EXISTS (SELECT 1 FROM mart.dim_date d WHERE d.date_key = f.delivery_date_key)
    UNION ALL SELECT 'fact_post.publish_date_key ' || f.post_id FROM mart.fact_post f
      WHERE NOT EXISTS (SELECT 1 FROM mart.dim_date d WHERE d.date_key = f.publish_date_key)
    UNION ALL SELECT 'fact_lead_stage.lead_id ' || s.lead_id FROM mart.fact_lead_stage s
      WHERE NOT EXISTS (SELECT 1 FROM mart.fact_lead f WHERE f.lead_id = s.lead_id)), NULL
)
SELECT check_id, severity, description, cardinality(ids) AS failing_rows,
  CASE WHEN cardinality(ids) > 0
    THEN array_to_string(ids[1:5], ', ') || CASE WHEN cardinality(ids) > 5 THEN ', ...' ELSE '' END
         || COALESCE(' - ' || extra, '')
  END AS detail
FROM c
ORDER BY check_id;
