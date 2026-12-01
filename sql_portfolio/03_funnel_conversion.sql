-- Funnel and conversion (Q09 to Q13)
-- PostgreSQL. Run one query at a time in VS Code, or all of them with: python -m auxen_growth.analytics.portfolio run
-- Findings are written only after running on real data (blueprint rule 11); nothing here is pre-filled.

-- Q09 | Track: Auxen | Techniques: GROUP BY on a stage table, subquery
-- Business question: How many leads reach each stage of the funnel?
-- Why it matters: Shows where the funnel narrows.
-- Expected output columns: stage, stage_order, leads, pct_of_all_leads
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
SELECT stage, stage_order,
       COUNT(*) AS leads,
       ROUND(100.0 * COUNT(*) / (SELECT COUNT(*) FROM mart.fact_lead), 1) AS pct_of_all_leads
FROM mart.fact_lead_stage
GROUP BY stage, stage_order
ORDER BY stage_order;

-- Q10 | Track: Auxen | Techniques: COUNT FILTER, JOIN
-- Business question: For each source: leads, qualified, proposals, won and win rate.
-- Why it matters: Shows which sources lose leads where. (This query is ported to MySQL and SQL Server.)
-- Expected output columns: source, leads, qualified, proposals, won, win_rate_pct
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
SELECT c.channel_code AS source,
       COUNT(*) AS leads,
       COUNT(*) FILTER (WHERE f.qualified_flag) AS qualified,
       COUNT(*) FILTER (WHERE f.proposal_sent_date IS NOT NULL) AS proposals,
       COUNT(*) FILTER (WHERE f.outcome = 'won') AS won,
       ROUND(100.0 * COUNT(*) FILTER (WHERE f.outcome = 'won') / NULLIF(COUNT(*), 0), 1) AS win_rate_pct
FROM mart.fact_lead f
JOIN mart.dim_channel c ON c.channel_key = f.channel_key
GROUP BY c.channel_code
ORDER BY leads DESC, source;

-- Q11 | Track: Auxen | Techniques: two-column GROUP BY, COALESCE
-- Business question: Win rate by service and client type, counting only decided leads.
-- Why it matters: Different customers may behave differently; small groups must be read with care.
-- Expected output columns: service, client_type, leads, won, decided_win_rate_pct
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
SELECT s.service_code AS service,
       COALESCE(f.client_type, 'unknown') AS client_type,
       COUNT(*) AS leads,
       COUNT(*) FILTER (WHERE f.outcome = 'won') AS won,
       ROUND(100.0 * COUNT(*) FILTER (WHERE f.outcome = 'won') / NULLIF(COUNT(*) FILTER (WHERE f.is_decided), 0), 1) AS decided_win_rate_pct
FROM mart.fact_lead f
JOIN mart.dim_service s ON s.service_key = f.service_key
GROUP BY s.service_code, COALESCE(f.client_type, 'unknown')
ORDER BY service, client_type;

-- Q12 | Track: Auxen | Techniques: CTE, LAG
-- Business question: How many leads drop out between one funnel stage and the next?
-- Why it matters: Points at the stage where effort is wasted.
-- Expected output columns: stage, leads, previous_stage_leads, dropped, conversion_pct
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
WITH counts AS (
  SELECT stage, stage_order, COUNT(*) AS leads
  FROM mart.fact_lead_stage
  WHERE stage <> 'lost'
  GROUP BY stage, stage_order
)
SELECT stage, leads,
       LAG(leads) OVER (ORDER BY stage_order) AS previous_stage_leads,
       LAG(leads) OVER (ORDER BY stage_order) - leads AS dropped,
       ROUND(100.0 * leads / NULLIF(LAG(leads) OVER (ORDER BY stage_order), 0), 1) AS conversion_pct
FROM counts
ORDER BY stage_order;

-- Q13 | Track: Auxen | Techniques: COUNT FILTER, two denominators
-- Business question: What is the win rate counting all leads, and counting only decided leads?
-- Why it matters: Open leads are not failures yet, so the raw rate understates how well sales is doing.
-- Expected output columns: leads, won, decided, win_rate_pct, decided_win_rate_pct
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
SELECT COUNT(*) AS leads,
       COUNT(*) FILTER (WHERE outcome = 'won') AS won,
       COUNT(*) FILTER (WHERE is_decided) AS decided,
       ROUND(100.0 * COUNT(*) FILTER (WHERE outcome = 'won') / NULLIF(COUNT(*), 0), 1) AS win_rate_pct,
       ROUND(100.0 * COUNT(*) FILTER (WHERE outcome = 'won') / NULLIF(COUNT(*) FILTER (WHERE is_decided), 0), 1) AS decided_win_rate_pct
FROM mart.fact_lead;
