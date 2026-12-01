-- Business case queries (Q38 to Q40)
-- PostgreSQL. Run one query at a time in VS Code, or all of them with: python -m auxen_growth.analytics.portfolio run
-- Findings are written only after running on real data (blueprint rule 11); nothing here is pre-filled.

-- Q38 | Track: Auxen | Techniques: CTE, ROW_NUMBER for first win, NULLIF
-- Business question: What does each source cost per won deal and per new client?
-- Why it matters: Money spent on a source that brings no clients is money wasted. Costs stay empty when none were recorded.
-- Expected output columns: source, leads, won, revenue_inr, acquisition_cost_proxy_inr, cost_per_won_inr, cac_new_client_inr
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
WITH first_win AS (
  SELECT lead_id, ROW_NUMBER() OVER (PARTITION BY client_key ORDER BY outcome_date, lead_id) AS rk
  FROM mart.fact_lead
  WHERE outcome = 'won' AND client_key IS NOT NULL
),
base AS (
  SELECT f.*, c.channel_code, (w.rk = 1) AS is_new_client_win
  FROM mart.fact_lead f
  JOIN mart.dim_channel c ON c.channel_key = f.channel_key
  LEFT JOIN first_win w ON w.lead_id = f.lead_id
)
SELECT channel_code AS source,
       COUNT(*) AS leads,
       COUNT(*) FILTER (WHERE outcome = 'won') AS won,
       COALESCE(SUM(revenue_inr), 0) AS revenue_inr,
       SUM(acquisition_cost_proxy_inr) AS acquisition_cost_proxy_inr,
       ROUND(NULLIF(SUM(acquisition_cost_proxy_inr), 0) / NULLIF(COUNT(*) FILTER (WHERE outcome = 'won'), 0), 2) AS cost_per_won_inr,
       ROUND(NULLIF(SUM(acquisition_cost_proxy_inr), 0) / NULLIF(COUNT(*) FILTER (WHERE is_new_client_win), 0), 2) AS cac_new_client_inr
FROM base
GROUP BY channel_code
ORDER BY leads DESC, source;

-- Q39 | Track: Auxen | Techniques: COUNT FILTER, ratios over projects with known costs
-- Business question: Which services earn the best margin and hourly rate?
-- Why it matters: Revenue alone hides services that eat your time. Margin uses only projects whose costs were recorded.
-- Expected output columns: service, projects, revenue_inr, gross_profit_inr, gross_margin_pct, effective_hourly_rate_inr
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
SELECT s.service_code AS service,
       COUNT(*) AS projects,
       COALESCE(SUM(p.revenue_inr), 0) AS revenue_inr,
       SUM(p.gross_profit_inr) AS gross_profit_inr,
       ROUND(100.0 * SUM(p.gross_profit_inr) / NULLIF(SUM(p.revenue_inr) FILTER (WHERE p.costs_recorded), 0), 1) AS gross_margin_pct,
       ROUND(SUM(p.revenue_inr) FILTER (WHERE p.actual_hours > 0) / NULLIF(SUM(p.actual_hours), 0), 2) AS effective_hourly_rate_inr
FROM mart.fact_project p
JOIN mart.dim_service s ON s.service_key = p.service_key
GROUP BY s.service_code
ORDER BY revenue_inr DESC, service;

-- Q40 | Track: Auxen | Techniques: percentile_cont on won leads
-- Business question: How long does it take to close a won deal, by source (median)?
-- Why it matters: The median is not distorted by one unusually slow deal.
-- Expected output columns: source, won_deals, median_days_to_close
-- Interpretation (written after running): TODO. Run this on your own data, then write what you see here in one or two sentences.
-- Recommendation (written after running): TODO. After you have read the result, write what you would do about it.
SELECT c.channel_code AS source,
       COUNT(*) AS won_deals,
       ROUND((percentile_cont(0.5) WITHIN GROUP (ORDER BY f.days_to_close))::numeric, 1) AS median_days_to_close
FROM mart.fact_lead f
JOIN mart.dim_channel c ON c.channel_key = f.channel_key
WHERE f.outcome = 'won'
GROUP BY c.channel_code
ORDER BY won_deals DESC, source;
