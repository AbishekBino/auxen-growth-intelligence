-- Basic filtering and aggregation (Q01 to Q04)
-- PostgreSQL. Run one query at a time in VS Code, or all of them with: python -m auxen_growth.analytics.portfolio run
-- Findings are written only after running on real data (blueprint rule 11); nothing here is pre-filled.

-- Q01 | Track: Auxen | Techniques: GROUP BY, COUNT FILTER
-- Business question: How many leads came from each source, and how many are won, lost or still open?
-- Why it matters: It is the first picture of where business comes from, before any deeper analysis.
-- Expected output columns: source, leads, won, lost, open
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
SELECT c.channel_code AS source,
       COUNT(*) AS leads,
       COUNT(*) FILTER (WHERE f.outcome = 'won')  AS won,
       COUNT(*) FILTER (WHERE f.outcome = 'lost') AS lost,
       COUNT(*) FILTER (WHERE f.outcome = 'open') AS open
FROM mart.fact_lead f
JOIN mart.dim_channel c ON c.channel_key = f.channel_key
GROUP BY c.channel_code
ORDER BY leads DESC, source;

-- Q02 | Track: Auxen | Techniques: date_trunc, GROUP BY
-- Business question: How many leads arrive each month?
-- Why it matters: A rising or falling line shows whether marketing effort is working.
-- Expected output columns: month, leads
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
SELECT date_trunc('month', created_date)::date AS month,
       COUNT(*) AS leads
FROM mart.fact_lead
GROUP BY 1
ORDER BY 1;

-- Q03 | Track: Auxen | Techniques: JOIN, SUM, AVG
-- Business question: How much revenue does each service bring in?
-- Why it matters: Shows which services pay the bills.
-- Expected output columns: service, projects, revenue_inr, avg_revenue_inr
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
SELECT s.service_code AS service,
       COUNT(*) AS projects,
       SUM(p.revenue_inr) AS revenue_inr,
       ROUND(AVG(p.revenue_inr), 2) AS avg_revenue_inr
FROM mart.fact_project p
JOIN mart.dim_service s ON s.service_key = p.service_key
GROUP BY s.service_code
ORDER BY revenue_inr DESC, service;

-- Q04 | Track: Auxen | Techniques: ORDER BY, LIMIT
-- Business question: Which 10 projects earned the most?
-- Why it matters: Big projects shape the year; you should know them by name.
-- Expected output columns: project_id, service_type, start_date, revenue_inr
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
SELECT project_id, service_type, start_date, revenue_inr
FROM mart.fact_project
ORDER BY revenue_inr DESC, project_id
LIMIT 10;
