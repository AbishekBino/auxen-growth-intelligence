-- Joins and relationships (Q05 to Q08)
-- PostgreSQL. Run one query at a time in VS Code, or all of them with: python -m auxen_growth.analytics.portfolio run
-- Findings are written only after running on real data (blueprint rule 11); nothing here is pre-filled.

-- Q05 | Track: Auxen | Techniques: JOIN across two tables, COUNT DISTINCT
-- Business question: How much revenue did each lead source produce, following the link from lead to project?
-- Why it matters: Connects marketing (the source) to money (the project).
-- Expected output columns: source, leads_with_projects, projects, revenue_inr
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
SELECT l.source,
       COUNT(DISTINCT l.lead_id) AS leads_with_projects,
       COUNT(p.project_id) AS projects,
       SUM(p.revenue_inr) AS revenue_inr
FROM raw.auxen_leads l
JOIN raw.auxen_projects p ON p.lead_id = l.lead_id
GROUP BY l.source
ORDER BY revenue_inr DESC, l.source;

-- Q06 | Track: Auxen | Techniques: anti-join (LEFT JOIN ... IS NULL), UNION ALL
-- Business question: Which records point at something that does not exist, or are missing a partner record?
-- Why it matters: Orphans silently drop out of joins and make totals wrong.
-- Expected output columns: problem, record_id
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
SELECT 'project without lead' AS problem, p.project_id AS record_id
FROM raw.auxen_projects p
LEFT JOIN raw.auxen_leads l ON l.lead_id = p.lead_id
WHERE p.lead_id IS NOT NULL AND l.lead_id IS NULL
UNION ALL
SELECT 'cost row without project', c.project_id
FROM raw.auxen_project_costs c
LEFT JOIN raw.auxen_projects p ON p.project_id = c.project_id
WHERE p.project_id IS NULL
UNION ALL
SELECT 'won lead without project', l.lead_id
FROM raw.auxen_leads l
LEFT JOIN raw.auxen_projects p ON p.lead_id = l.lead_id
WHERE l.outcome = 'won' AND p.project_id IS NULL
ORDER BY problem, record_id;

-- Q07 | Track: Auxen | Techniques: filtering, contradiction check
-- Business question: Which won leads never recorded a proposal?
-- Why it matters: A won deal with no proposal date is either a missing record or a different sales route; either way the funnel needs explaining.
-- Expected output columns: lead_id, source, created_date, outcome_date
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
SELECT lead_id, source, created_date, outcome_date
FROM raw.auxen_leads
WHERE outcome = 'won' AND proposal_sent_date IS NULL
ORDER BY created_date, lead_id;

-- Q08 | Track: Auxen | Techniques: CTE, COUNT FILTER
-- Business question: What share of clients bought more than once?
-- Why it matters: Repeat clients cost nothing to win and signal satisfaction.
-- Expected output columns: clients, repeat_clients, repeat_rate_pct
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
WITH per_client AS (
  SELECT client_id, COUNT(*) AS projects
  FROM raw.auxen_projects
  WHERE client_id IS NOT NULL
  GROUP BY client_id
)
SELECT COUNT(*) AS clients,
       COUNT(*) FILTER (WHERE projects > 1) AS repeat_clients,
       ROUND(100.0 * COUNT(*) FILTER (WHERE projects > 1) / NULLIF(COUNT(*), 0), 1) AS repeat_rate_pct
FROM per_client;
