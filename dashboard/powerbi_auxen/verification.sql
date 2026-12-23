-- Verification queries for the Auxen Power BI report. Run in any SQL tool against auxen_growth, then compare with the visual on screen.
-- A number on a page that does not match its query is a bug in the report (or an out-of-date refresh), not in the query.
-- Money is INR. Percentages have one decimal. Read every number together with its n.

-- V1 Page 1 cards: Leads, Qualified rate, Decided win rate, Cohort revenue, Gross profit
SELECT COUNT(*) AS leads,
       ROUND(100.0 * COUNT(*) FILTER (WHERE qualified_flag) / NULLIF(COUNT(*), 0), 1) AS qualified_rate_pct,
       ROUND(100.0 * COUNT(*) FILTER (WHERE outcome = 'won') / NULLIF(COUNT(*) FILTER (WHERE outcome IN ('won', 'lost')), 0), 1) AS decided_win_rate_pct,
       COALESCE(SUM(revenue_inr), 0) AS cohort_revenue_inr
FROM mart.fact_lead;

-- V2 Page 1 KPI tree: Leads x Win rate x Avg deal value must equal Cohort revenue
SELECT COUNT(*) AS leads,
       ROUND(100.0 * COUNT(*) FILTER (WHERE outcome = 'won') / NULLIF(COUNT(*), 0), 1) AS win_rate_pct,
       ROUND(SUM(revenue_inr) FILTER (WHERE outcome = 'won') / NULLIF(COUNT(*) FILTER (WHERE outcome = 'won'), 0), 2) AS avg_deal_value_inr,
       COALESCE(SUM(revenue_inr), 0) AS cohort_revenue_inr
FROM mart.fact_lead;

-- V3 Page 1 "what changed vs the prior 28 days" and the alert strip (fired = true means the rule triggered; n must pass the gate)
SELECT metric, current_value, previous_value, compared_value, threshold, n, fired FROM mart.v_kpi_alerts ORDER BY metric;

-- V4 Page 2 funnel by channel
SELECT channel_code, channel_group, leads, qualified, proposals, won, lost, decided_win_rate_pct, qualified_rate_pct, revenue_inr, sufficient_n
FROM mart.v_funnel_by_channel ORDER BY leads DESC, channel_code;

-- V5 Page 2 stage conversion
SELECT stage_from, stage_to, entered_from, reached_to, conversion_pct, drop_off_count FROM mart.v_stage_conversion ORDER BY 1, 2;

-- V6 Page 2 lost reasons
SELECT channel_code, lost_reason, n FROM mart.v_lost_reasons ORDER BY n DESC, channel_code, lost_reason;

-- V7 Page 3 channel scorecard (sufficient_n is false when a channel has fewer leads than comparison_min_n)
SELECT channel_code, leads, won, win_rate_pct, revenue_inr, avg_deal_value_inr, revenue_per_lead_inr, cost_per_won_inr,
       cac_new_client_inr, sufficient_n
FROM mart.v_channel_scorecard ORDER BY leads DESC, channel_code;

-- V8 Page 3 map: leads, deals and revenue by region (check what the region values look like before choosing a filled map)
SELECT region, leads, won, revenue_inr, sufficient_n FROM mart.v_funnel_by_region ORDER BY leads DESC, region;

-- V9 Page 4 service profitability
SELECT service_code, projects, projects_with_costs, revenue_inr, direct_cost_inr, gross_profit_inr, gross_margin_pct, roi_pct,
       effective_hourly_rate_inr, profit_after_labour_inr, median_hours_error_pct
FROM mart.v_service_profitability ORDER BY revenue_inr DESC, service_code;

-- V10 Page 4 client concentration (Pareto)
SELECT client_key, revenue_inr, cum_share, client_pct FROM mart.v_client_concentration ORDER BY revenue_inr DESC, client_key;

-- V11 Page 5 content performance by format
SELECT format, posts, avg_reach, avg_like_rate, avg_comment_rate, avg_save_share_rate, profile_visits_total, sufficient_n
FROM mart.v_content_performance ORDER BY posts DESC, format;

-- V12 Page 5 experiment results (empty until EXP-001 has been run)
SELECT exp_id, scope, metric, arm, n, mean_value, ci_low, ci_high, effect_abs, p_value, underpowered, decision_note
FROM mart.experiment_result ORDER BY run_at DESC, metric, arm;
