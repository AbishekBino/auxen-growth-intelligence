"""Stage 7 tests: the dashboard views. All data here is SYNTHETIC; every expected number is worked out by hand."""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text

from auxen_growth.db import get_engine
from auxen_growth.ingest.auxen_files import ingest_all
from auxen_growth.ingest.contracts import LEADS, POSTS, PROJECTS
from auxen_growth.ingest.retail import ingest_retail
from auxen_growth.transform import marts
from test_stage4 import lead, post, project, write_csv
from test_stage6 import RATE, build, retail_folder, write_auxen

pytestmark = pytest.mark.usefixtures("clean_db")


def rows(sql):
    with get_engine().connect() as conn:
        return [dict(r) for r in conn.execute(text(sql)).mappings()]


def by(sql, key):
    return {r[key]: r for r in rows(sql)}


def scalar(sql):
    with get_engine().connect() as conn:
        return conn.execute(text(sql)).scalar()


def load_leads(folder, leads, projects=None, posts=None):
    write_csv(folder, LEADS, leads)
    if projects is not None:
        write_csv(folder, PROJECTS, projects)
    if posts is not None:
        write_csv(folder, POSTS, posts)
    summary = ingest_all(1, folder)
    assert not summary.aborted
    assert all(r.rejected == 0 for r in summary.results if r.status == "loaded")
    build()


def test_funnel_by_channel_service_client_type_and_region(tmp_path):
    write_auxen(tmp_path)
    build()
    ch = by("SELECT * FROM mart.v_funnel_by_channel", "channel_code")
    assert set(ch) == {"referral", "whatsapp", "cold_outreach", "instagram_dm"}
    wa = ch["whatsapp"]
    assert (wa["leads"], wa["qualified"], wa["proposals"], wa["won"], wa["lost"]) == (1, 1, 1, 1, 0)
    assert wa["win_rate_pct"] == Decimal("100.0") and wa["decided_win_rate_pct"] == Decimal("100.0")
    assert wa["revenue_inr"] == 25000 and wa["channel_group"] == "direct_message" and wa["sufficient_n"] is False
    assert ch["referral"]["decided_win_rate_pct"] is None and ch["referral"]["win_rate_pct"] == Decimal("0.0")
    assert ch["cold_outreach"]["lost"] == 1 and ch["cold_outreach"]["decided_win_rate_pct"] == Decimal("0.0")
    assert ch["instagram_dm"]["revenue_inr"] == 40000
    sv = by("SELECT * FROM mart.v_funnel_by_service", "service_code")
    assert sv["web_dev"]["leads"] == 2 and sv["web_dev"]["lost"] == 1 and sv["graphic_design"]["service_family"] == "design"
    assert sv["ai_automation"]["revenue_inr"] == 40000
    (ct,) = rows("SELECT * FROM mart.v_funnel_by_client_type")
    assert (ct["client_type"], ct["leads"], ct["won"], ct["revenue_inr"]) == ("unknown", 4, 2, 65000)
    (rg,) = rows("SELECT * FROM mart.v_funnel_by_region")
    assert (rg["region"], rg["leads"]) == ("unknown", 4)


def test_decided_win_rate_is_higher_than_win_rate_when_leads_are_still_open(tmp_path):  # T-18
    load_leads(tmp_path, [
        lead(10, outcome="won", outcome_date="2026-02-01", client_id="TC-010"),
        lead(11, outcome="lost", outcome_date="2026-02-02", lost_reason="price"),
        lead(12), lead(13),
    ])
    (row,) = rows("SELECT * FROM mart.v_funnel_by_channel")
    assert (row["leads"], row["won"], row["lost"]) == (4, 1, 1)
    assert row["win_rate_pct"] == Decimal("25.0") and row["decided_win_rate_pct"] == Decimal("50.0")
    assert row["sufficient_n"] is False


def test_small_n_gate_turns_true_at_ten_leads(tmp_path):
    load_leads(tmp_path, [lead(n) for n in range(30, 40)])
    (row,) = rows("SELECT sufficient_n, leads FROM mart.v_funnel_by_channel")
    assert (row["leads"], row["sufficient_n"]) == (10, True)


def test_stage_conversion(tmp_path):
    write_auxen(tmp_path)
    build()
    conv = {(r["stage_from"], r["stage_to"]): r for r in rows("SELECT * FROM mart.v_stage_conversion")}
    a = conv[("lead", "qualified")]
    assert (a["entered_from"], a["reached_to"], a["conversion_pct"], a["drop_off_count"]) == (4, 1, Decimal("25.0"), 3)
    b = conv[("qualified", "proposal")]
    assert (b["entered_from"], b["reached_to"], b["conversion_pct"]) == (1, 1, Decimal("100.0"))
    assert conv[("proposal", "won")]["reached_to"] == 1


def test_monthly_pipeline_fills_empty_months(tmp_path):
    load_leads(tmp_path, [lead(1), lead(2), lead(3, created_date="2026-02-15"), lead(4, created_date="2026-02-15"),
                          lead(5, created_date="2026-02-15"), lead(6, created_date="2026-04-20")])
    m = rows("SELECT * FROM mart.v_monthly_pipeline ORDER BY month")
    assert [r["month"] for r in m] == [date(2026, 1, 1), date(2026, 2, 1), date(2026, 3, 1), date(2026, 4, 1)]
    assert [r["leads"] for r in m] == [2, 3, 0, 1]
    assert [r["leads_mom_delta"] for r in m] == [None, 1, -3, 1]
    assert [r["leads_3m_avg"] for r in m] == [Decimal("2.0"), Decimal("2.5"), Decimal("1.7"), Decimal("1.3")]
    assert [r["cum_leads"] for r in m] == [2, 5, 5, 6]


def test_monthly_booked_revenue(tmp_path):
    write_auxen(tmp_path)
    build()
    m = rows("SELECT * FROM mart.v_monthly_booked_revenue ORDER BY month")
    assert [(r["month"], r["projects_started"], r["booked_revenue_inr"]) for r in m] == [
        (date(2026, 2, 1), 1, 25000), (date(2026, 3, 1), 3, 55000)]
    assert [r["mom_pct"] for r in m] == [None, Decimal("120.0")]


def test_cycle_time_and_lost_reasons(tmp_path):
    write_auxen(tmp_path)
    build()
    ct = {(r["channel_code"], r["service_code"]): r for r in rows("SELECT * FROM mart.v_cycle_time")}
    wa = ct[("whatsapp", "graphic_design")]
    assert (wa["median_days_to_qualify"], wa["median_days_to_proposal"], wa["median_days_to_close"], wa["n_won"]) == (
        Decimal("5.0"), Decimal("10.0"), Decimal("22.0"), 1)
    dm = ct[("instagram_dm", "ai_automation")]
    assert dm["median_days_to_close"] == Decimal("50.0") and dm["median_days_to_qualify"] is None
    assert rows("SELECT * FROM mart.v_lost_reasons") == [{"channel_code": "cold_outreach", "lost_reason": "price", "n": 1}]


def test_lost_reason_missing_is_shown_as_unspecified(tmp_path):
    load_leads(tmp_path, [lead(1, outcome="lost", outcome_date="2026-02-01")])
    assert rows("SELECT lost_reason, n FROM mart.v_lost_reasons") == [{"lost_reason": "unspecified", "n": 1}]


def test_cohort_win_rate_hides_windows_that_are_not_complete_yet(tmp_path):
    write_auxen(tmp_path)   # latest date in the data is 2026-03-10
    build()
    (row,) = rows("SELECT * FROM mart.v_cohort_win_rate")
    assert row["cohort_month"] == date(2026, 1, 1) and row["leads"] == 4
    assert row["won_30d"] == 1      # TL-0002 closed in 22 days; TL-0004 took 50
    assert row["won_60d"] is None and row["won_90d"] is None   # month end + 60 days is after the data ends


def test_channel_scorecard_costs_and_cac(tmp_path):
    load_leads(tmp_path, [
        lead(20, source="marketplace_freelance", outcome="won", outcome_date="2026-02-01", client_id="TC-020",
             qualified_flag="true", qualified_date="2026-01-12", acquisition_effort_hours="4", ad_spend_inr="200"),
        lead(21, source="marketplace_freelance", outcome="won", outcome_date="2026-02-10", client_id="TC-020",
             acquisition_effort_hours="1"),
        lead(22, source="marketplace_freelance", outcome="lost", outcome_date="2026-02-12"),
        lead(23, source="referral"),
    ], projects=[
        project(20, lead_id="TL-0020", client_id="TC-020", revenue_inr="30000", start_date="2026-02-02", delivery_date="2026-02-05"),
        project(21, lead_id="TL-0021", client_id="TC-020", revenue_inr="10000", start_date="2026-02-11", delivery_date="2026-02-15"),
    ])
    sc = by("SELECT * FROM mart.v_channel_scorecard", "channel_code")
    mk, ref = sc["marketplace_freelance"], sc["referral"]
    cost = 5 * RATE + 200
    assert (mk["leads"], mk["won"], mk["win_rate_pct"], mk["revenue_inr"]) == (3, 2, Decimal("66.7"), 40000)
    assert mk["avg_deal_value_inr"] == 20000 and mk["revenue_per_lead_inr"] == Decimal("13333.33") and mk["effort_hours"] == 5
    assert mk["acquisition_cost_proxy_inr"] == cost
    assert mk["cost_per_won_inr"] == round(cost / 2, 2)
    assert mk["cac_new_client_inr"] == cost                 # only the first won lead of TC-020 is a new-client win
    assert mk["cost_per_qualified_lead_inr"] == cost        # one qualified lead
    assert mk["revenue_to_cost_ratio"] == round(Decimal(40000) / cost, 2)
    assert ref["acquisition_cost_proxy_inr"] == 0 and ref["cost_per_won_inr"] is None and ref["revenue_to_cost_ratio"] is None


def test_service_profitability_keeps_unknown_costs_out_of_the_margin(tmp_path):
    write_auxen(tmp_path)
    build()
    sp = by("SELECT * FROM mart.v_service_profitability", "service_code")
    g = sp["graphic_design"]
    assert (g["projects"], g["projects_with_costs"], g["revenue_inr"], g["direct_cost_inr"], g["gross_profit_inr"]) == (1, 1, 25000, 1500, 23500)
    assert g["gross_margin_pct"] == Decimal("94.0") and g["roi_pct"] == Decimal("1566.7")
    assert g["effective_hourly_rate_inr"] == Decimal("1000.00") and g["median_hours_error_pct"] == Decimal("25.0")
    assert g["profit_after_labour_inr"] == 23500 - 25 * RATE
    ai = sp["ai_automation"]
    assert (ai["projects"], ai["projects_with_costs"], ai["revenue_inr"]) == (1, 0, 40000)
    assert ai["direct_cost_inr"] is None and ai["gross_margin_pct"] is None and ai["roi_pct"] is None
    assert ai["effective_hourly_rate_inr"] is None and ai["median_hours_error_pct"] is None
    assert sp["other"]["revenue_inr"] == 5000 and sp["web_dev"]["revenue_inr"] == 10000


def test_client_concentration_and_repeat_clients(tmp_path):
    write_auxen(tmp_path)
    build()
    cc = rows("SELECT * FROM mart.v_client_concentration ORDER BY cum_share")
    assert [(r["client_key"], r["revenue_inr"], r["cum_share"], r["client_pct"]) for r in cc] == [
        (2, 40000, Decimal("0.5000"), Decimal("0.3333")),
        (1, 35000, Decimal("0.9375"), Decimal("0.6667")),
        (3, 5000, Decimal("1.0000"), Decimal("1.0000"))]
    (rc,) = rows("SELECT * FROM mart.v_repeat_clients")
    assert (rc["clients"], rc["repeat_clients"], rc["repeat_rate_pct"], rc["avg_revenue_per_client_inr"]) == (
        3, 1, Decimal("33.3"), Decimal("26666.67"))


def test_content_performance_and_post_to_lead_link(tmp_path):
    write_auxen(tmp_path)
    build()
    (cp,) = rows("SELECT * FROM mart.v_content_performance")
    assert (cp["format"], cp["posts"], cp["avg_reach"], cp["avg_like_rate"], cp["avg_save_share_rate"]) == (
        "reel", 2, Decimal("1000.0"), Decimal("0.1000"), Decimal("0.0500"))
    assert cp["avg_comment_rate"] == Decimal("0.0050") and cp["sufficient_n"] is False
    load_leads(tmp_path, [
        lead(1, source="instagram_organic", created_date="2026-01-14", outcome="won", outcome_date="2026-02-01", client_id="TC-001"),
        lead(2, source="instagram_dm", created_date="2026-01-18"),
        lead(3, source="whatsapp", created_date="2026-01-15"),
        lead(4, source="instagram_organic", created_date="2026-01-19"),   # day 8: outside the 7-day window
    ], posts=[post(1), post(2, publish_datetime="2026-03-01 09:00")])
    link = by("SELECT * FROM mart.v_post_to_lead_link", "post_id")
    assert (link["TIG-0001"]["instagram_leads_7d"], link["TIG-0001"]["won_leads_7d"]) == (2, 1)
    assert link["TIG-0002"]["instagram_leads_7d"] == 0


def kpi(metric):
    return by("SELECT * FROM mart.v_kpi_alerts", "metric")[metric]


def test_kpi_alert_fires_on_a_big_drop_with_enough_data(tmp_path):  # T-17, part 1
    leads = [lead(100 + i, created_date="2026-05-20") for i in range(20)]
    leads += [lead(200 + i, created_date="2026-06-10") for i in range(13)] + [lead(300, created_date="2026-06-30")]
    load_leads(tmp_path, leads)
    row = kpi("leads_28d_change_pct")
    assert (row["current_value"], row["previous_value"], row["threshold"], row["n"]) == (14, 20, -15, 20)
    assert row["compared_value"] == Decimal("-30.0") and row["fired"] is True
    assert kpi("revenue_28d_change_pct")["fired"] is False and kpi("decided_win_rate_90d_pct")["fired"] is False


def test_kpi_alert_stays_quiet_when_there_are_too_few_leads(tmp_path):  # T-17, part 2
    leads = [lead(100 + i, created_date="2026-05-20") for i in range(5)]
    leads += [lead(200 + i, created_date="2026-06-10") for i in range(2)] + [lead(300, created_date="2026-06-30")]
    load_leads(tmp_path, leads)
    row = kpi("leads_28d_change_pct")
    assert row["compared_value"] == Decimal("-40.0") and row["n"] == 5 and row["fired"] is False   # n is below the gate of 10


def test_decided_win_rate_alert(tmp_path):
    leads = [lead(100, outcome="won", outcome_date="2026-06-20", client_id="TC-100", created_date="2026-06-01")]
    leads += [lead(101 + i, outcome="lost", outcome_date="2026-06-20", created_date="2026-06-01") for i in range(11)]
    load_leads(tmp_path, leads)
    row = kpi("decided_win_rate_90d_pct")
    assert (row["current_value"], row["n"], row["fired"]) == (Decimal("8.3"), 12, True)


def test_pipeline_health(tmp_path):
    write_auxen(tmp_path)
    build()
    with get_engine().begin() as conn:
        conn.execute(text("DELETE FROM ops.dq_result"))
        conn.execute(text("DELETE FROM ops.file_load_log"))
        conn.execute(text("DELETE FROM ops.pipeline_run"))
        conn.execute(text("INSERT INTO ops.pipeline_run (step, status) VALUES ('ingest-auxen', 'success'), ('build-marts', 'failed')"))
        conn.execute(text(
            "INSERT INTO ops.file_load_log (file_name, sha256, rows_in_file, rows_inserted, rows_updated, rows_unchanged, rows_rejected, loaded_at) VALUES "
            "('auxen_leads.csv', 'a', 5, 2, 0, 0, 3, now() - interval '2 days'), "
            "('auxen_leads.csv', 'b', 5, 4, 0, 0, 1, now()), "
            "('auxen_projects.csv', 'c', 5, 3, 0, 0, 2, now())"))
        conn.execute(text(
            "INSERT INTO ops.dq_result (run_id, check_id, severity, passed, failing_rows) VALUES "
            "(4, 'X', 'error', false, 1), (4, 'Y', 'error', false, 1), (4, 'Z', 'error', false, 1), "
            "(5, 'A', 'error', false, 2), (5, 'B', 'error', false, 1), (5, 'C', 'error', true, 0), (5, 'D', 'warning', false, 7)"))
    (h,) = rows("SELECT * FROM mart.v_pipeline_health")
    assert h["last_status"] == "failed" and h["last_run_at"] is not None
    assert h["rows_rejected_last_run"] == 3      # the newest load of each file: 1 + 2
    assert h["open_dq_errors"] == 2              # only the latest dq run, only failed checks of severity error
    assert h["stale_data_days"] == scalar("SELECT CURRENT_DATE - DATE '2026-01-10'")


def test_retail_kpis_monthly_revenue_and_returns(tmp_path):
    write_auxen(tmp_path)
    ingest_retail(1, retail_folder(tmp_path))
    build()
    (k,) = rows("SELECT * FROM mart.v_retail_kpis")
    assert (k["net_revenue"], k["gross_sales"], k["returns_value"], k["return_rate_pct"]) == (
        Decimal("305.44"), Decimal("310.84"), Decimal("5.40"), Decimal("1.7"))
    assert (k["orders"], k["active_customers"], k["aov"]) == (7, 3, Decimal("44.41"))
    m = rows("SELECT * FROM mart.v_retail_monthly_revenue ORDER BY month")
    assert len(m) == 13 and m[0]["month"] == date(2009, 12, 1) and m[-1]["month"] == date(2010, 12, 1)
    dec09, jan10, dec10 = m[0], m[1], m[-1]
    assert (dec09["net_revenue"], dec09["orders"], dec09["active_customers"], dec09["aov"]) == (Decimal("180.10"), 4, 2, Decimal("45.85"))
    assert (jan10["net_revenue"], jan10["orders"], jan10["mom_pct"]) == (Decimal("0.00"), 0, Decimal("-100.0"))
    assert (dec10["net_revenue"], dec10["orders"], dec10["aov"]) == (Decimal("125.34"), 3, Decimal("42.48"))
    assert dec10["yoy_pct"] == Decimal("-30.4") and dec10["mom_pct"] is None and dec10["ytd_revenue"] == Decimal("125.34")
    assert dec09["ytd_revenue"] == Decimal("180.10") and dec09["is_partial_month"] is False
    ret = by("SELECT * FROM mart.v_retail_returns", "month")
    assert (ret[date(2009, 12, 1)]["returns_value"], ret[date(2009, 12, 1)]["return_lines"], ret[date(2009, 12, 1)]["return_rate_pct"]) == (
        Decimal("3.30"), 1, Decimal("1.8"))
    assert ret[date(2010, 12, 1)]["return_rate_pct"] == Decimal("1.6")
    ctry = by("SELECT * FROM mart.v_retail_country_revenue", "country_name")
    assert ctry["United Kingdom"]["net_revenue"] == Decimal("299.14") and ctry["United Kingdom"]["share_pct"] == Decimal("97.9")
    assert ctry["Unknown"]["net_revenue"] == Decimal("6.30")


def test_retail_cohorts_rfm_and_pareto(tmp_path):
    write_auxen(tmp_path)
    ingest_retail(1, retail_folder(tmp_path))
    build()
    coh = {(r["cohort_month"], r["month_index"]): r for r in rows("SELECT * FROM mart.v_retail_cohort_retention")}
    assert set(coh) == {(date(2009, 12, 1), 0), (date(2010, 12, 1), 0)}
    assert (coh[(date(2009, 12, 1), 0)]["cohort_size"], coh[(date(2009, 12, 1), 0)]["retention_pct"]) == (2, Decimal("100.0"))
    rfm = by("SELECT * FROM mart.v_retail_rfm_scored", "customer_key")
    assert (rfm[1]["recency_days"], rfm[1]["frequency"], rfm[1]["monetary"]) == (366, 2, Decimal("195.00"))
    assert (rfm[3]["r_score"], rfm[3]["f_score"], rfm[3]["segment"]) == (3, 3, "Loyal")
    seg = by("SELECT * FROM mart.v_retail_rfm_segments", "segment")
    assert {k: v["customers"] for k, v in seg.items()} == {"Lost": 2, "Loyal": 1}
    pc = rows("SELECT * FROM mart.v_retail_pareto_customers ORDER BY revenue DESC")
    assert [r["entity_key"] for r in pc] == [1, 3, 2] and pc[0]["abc_class"] == "A"
    pp = rows("SELECT * FROM mart.v_retail_pareto_products")
    assert len(pp) == 7      # the product that only appears on a return line has no sales


def test_every_view_runs(tmp_path):
    write_auxen(tmp_path)
    ingest_retail(1, retail_folder(tmp_path))
    build()
    for name in marts.AUXEN_VIEWS + marts.RETAIL_VIEWS:
        scalar(f"SELECT count(*) FROM (SELECT * FROM mart.{name}) x")


def test_build_seeds_thresholds_and_segment_rules(tmp_path):
    write_auxen(tmp_path)
    ingest_retail(1, retail_folder(tmp_path))
    build()
    assert scalar("SELECT count(*) FROM ops.kpi_threshold WHERE active") == 3
    assert scalar("SELECT comparison FROM ops.kpi_threshold WHERE metric = 'decided_win_rate_90d_pct'") == "lt"
    assert [r["segment"] for r in rows("SELECT segment FROM mart.rfm_segment_rules ORDER BY priority")] == [
        "Champions", "Loyal", "New", "At Risk", "Lost", "Needs Attention"]


def test_retail_views_disappear_when_there_is_no_retail_data(tmp_path):
    write_auxen(tmp_path)
    ingest_retail(1, retail_folder(tmp_path))
    build()
    with get_engine().begin() as conn:
        conn.execute(text("DROP TABLE staging.stg_retail_lines"))
    result = build()
    assert "retail marts skipped" in result.message
    assert scalar("SELECT to_regclass('mart.v_retail_kpis') IS NULL") is True
    assert scalar("SELECT to_regclass('mart.retail_rfm') IS NULL") is True
    assert scalar("SELECT count(*) FROM mart.v_funnel_by_channel") == 4   # the Auxen views are still there


def test_bad_kpi_threshold_file_is_a_readable_error(tmp_path, monkeypatch):
    write_auxen(tmp_path)
    bad = tmp_path / "kpi.csv"
    bad.write_text("metric,comparison,threshold,window_days,min_n,active\nleads_28d_change_pct,weird,-15,28,10,true\n", encoding="utf-8")
    monkeypatch.setattr(marts, "KPI_PATH", bad)
    with pytest.raises(marts.MartBuildError, match="line 2"):
        build()
