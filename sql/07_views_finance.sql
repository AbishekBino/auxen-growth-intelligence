-- Finance views (Auxen). Money is INR. Booked revenue is grouped by project START date.
-- Profit figures use only projects whose costs were recorded: unknown cost is not zero cost.

DROP VIEW IF EXISTS mart.v_monthly_booked_revenue CASCADE;
CREATE VIEW mart.v_monthly_booked_revenue AS
WITH bounds AS (
  SELECT date_trunc('month', MIN(start_date))::date AS first_month,
         date_trunc('month', MAX(start_date))::date AS last_month
  FROM mart.fact_project
),
months AS (
  SELECT g.m::date AS month FROM bounds, generate_series(bounds.first_month, bounds.last_month, interval '1 month') AS g(m)
),
agg AS (
  SELECT date_trunc('month', start_date)::date AS month, COUNT(*) AS projects_started, SUM(revenue_inr) AS booked_revenue_inr
  FROM mart.fact_project WHERE start_date IS NOT NULL GROUP BY 1
)
SELECT m.month,
  COALESCE(a.projects_started, 0)    AS projects_started,
  COALESCE(a.booked_revenue_inr, 0)  AS booked_revenue_inr,
  ROUND(100.0 * (COALESCE(a.booked_revenue_inr, 0) - LAG(COALESCE(a.booked_revenue_inr, 0)) OVER (ORDER BY m.month))
        / NULLIF(LAG(COALESCE(a.booked_revenue_inr, 0)) OVER (ORDER BY m.month), 0), 1) AS mom_pct
FROM months m LEFT JOIN agg a USING (month);

-- revenue_inr covers ALL projects. The margin and ROI figures use only the projects with recorded costs.
DROP VIEW IF EXISTS mart.v_service_profitability CASCADE;
CREATE VIEW mart.v_service_profitability AS
SELECT s.service_code,
  COUNT(*) AS projects,
  COUNT(*) FILTER (WHERE p.costs_recorded) AS projects_with_costs,
  COALESCE(SUM(p.revenue_inr), 0) AS revenue_inr,
  SUM(p.total_direct_cost_inr) AS direct_cost_inr,
  SUM(p.gross_profit_inr) AS gross_profit_inr,
  ROUND(100.0 * SUM(p.gross_profit_inr) / NULLIF(SUM(p.revenue_inr) FILTER (WHERE p.costs_recorded), 0), 1) AS gross_margin_pct,
  ROUND(100.0 * SUM(p.gross_profit_inr) / NULLIF(SUM(p.total_direct_cost_inr), 0), 1) AS roi_pct,
  SUM(p.actual_hours) AS actual_hours,
  ROUND(SUM(p.revenue_inr) FILTER (WHERE p.actual_hours > 0) / NULLIF(SUM(p.actual_hours), 0), 2) AS effective_hourly_rate_inr,
  SUM(p.profit_after_labour_inr) AS profit_after_labour_inr,
  ROUND((percentile_cont(0.5) WITHIN GROUP (ORDER BY p.hours_error_pct::float8))::numeric, 1) AS median_hours_error_pct
FROM mart.fact_project p JOIN mart.dim_service s USING (service_key)
GROUP BY s.service_code;

-- Pareto of client revenue: cum_share is the running share of total revenue, biggest client first.
DROP VIEW IF EXISTS mart.v_client_concentration CASCADE;
CREATE VIEW mart.v_client_concentration AS
WITH r AS (
  SELECT client_key, SUM(revenue_inr) AS revenue_inr FROM mart.fact_project WHERE client_key IS NOT NULL GROUP BY client_key
),
x AS (
  SELECT client_key, revenue_inr,
    SUM(revenue_inr) OVER (ORDER BY revenue_inr DESC, client_key) AS cum_rev,
    SUM(revenue_inr) OVER () AS total_rev,
    ROW_NUMBER() OVER (ORDER BY revenue_inr DESC, client_key) AS rn,
    COUNT(*) OVER () AS n
  FROM r
)
SELECT client_key, revenue_inr,
  ROUND(cum_rev / NULLIF(total_rev, 0), 4) AS cum_share,
  ROUND(rn::numeric / n, 4) AS client_pct
FROM x;

DROP VIEW IF EXISTS mart.v_repeat_clients CASCADE;
CREATE VIEW mart.v_repeat_clients AS
SELECT COUNT(*) AS clients,
  COUNT(*) FILTER (WHERE is_repeat) AS repeat_clients,
  ROUND(100.0 * COUNT(*) FILTER (WHERE is_repeat) / NULLIF(COUNT(*), 0), 1) AS repeat_rate_pct,
  ROUND(SUM(total_revenue_inr) / NULLIF(COUNT(*), 0), 2) AS avg_revenue_per_client_inr
FROM mart.dim_client
WHERE projects_count > 0;
