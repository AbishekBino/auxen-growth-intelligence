"""Stage 6 tests: dimensions, facts and reconciliations R-02, R-03, R-04, R-07. All data here is SYNTHETIC."""
from datetime import date
from decimal import Decimal

import pytest
import yaml
from sqlalchemy import text

from auxen_growth.config import get_settings
from auxen_growth.db import get_engine
from auxen_growth.ingest.auxen_files import ingest_all
from auxen_growth.ingest.contracts import COSTS, LEADS, POSTS, PROJECTS, SERVICES, SOURCES
from auxen_growth.ingest.retail import ingest_retail
from auxen_growth.pipeline import main
from auxen_growth.transform import marts
from test_stage4 import cost, lead, post, project, write_csv
from test_stage5 import write_good_book

pytestmark = pytest.mark.usefixtures("clean_db")

RATE = Decimal(str(get_settings().internal_hourly_rate_inr))


def retail_folder(tmp_path):
    """The retail workbook gets its own folder (the retail loader wants exactly one file there)."""
    folder = tmp_path / "retail"
    folder.mkdir()
    write_good_book(folder)
    return folder


def write_auxen(folder):
    write_csv(folder, LEADS, [
        lead(1, acquisition_effort_hours="2", ad_spend_inr="100"),
        lead(2, outcome="won", outcome_date="2026-02-01", client_id="TC-001", qualified_flag="true",
             qualified_date="2026-01-15", proposal_sent_date="2026-01-20", source="whatsapp",
             service_interest="graphic_design"),
        lead(3, outcome="lost", outcome_date="2026-02-05", lost_reason="price", source="cold_outreach",
             lead_type="outbound"),
        lead(4, outcome="won", outcome_date="2026-03-01", client_id="TC-002", source="instagram_dm",
             service_interest="ai_automation"),
    ])
    write_csv(folder, PROJECTS, [
        project(1, lead_id="TL-0002", client_id="TC-001", service_type="graphic_design", revenue_inr="25000",
                start_date="2026-02-02", delivery_date="2026-02-20", estimated_hours="20", actual_hours="25"),
        project(2, lead_id="TL-0004", client_id="TC-002", service_type="ai_automation", revenue_inr="40000",
                start_date="2026-03-02", delivery_date="2026-03-20", estimated_hours="", actual_hours=""),
        project(3, lead_id="", client_id="TC-003", service_type="Instagram Handling", revenue_inr="5000",
                start_date="2026-03-05", delivery_date="2026-03-09"),
        project(4, lead_id="", client_id="TC-001", service_type="web_dev", revenue_inr="10000",
                start_date="2026-03-10", delivery_date="2026-03-15"),
    ])
    write_csv(folder, COSTS, [cost(1, hosting_cost_inr="1000"), {"project_id": "TP-0002"}])
    write_csv(folder, POSTS, [
        post(1, reach="1000", saves="40", shares="10", likes="100", comments="5"),
        post(2, reach="", saves="", shares="", likes="", comments=""),
    ])
    summary = ingest_all(1, folder)
    assert not summary.aborted and all(r.rejected == 0 for r in summary.results if r.status == "loaded")


def build():
    return marts.build_marts(1)


def scalar(sql):
    with get_engine().connect() as conn:
        return conn.execute(text(sql)).scalar()


def one(sql):
    with get_engine().connect() as conn:
        return conn.execute(text(sql)).mappings().one()


def test_config_files_cover_every_code():
    channels = yaml.safe_load(marts.CHANNELS_PATH.read_text(encoding="utf-8"))
    services = yaml.safe_load(marts.SERVICES_PATH.read_text(encoding="utf-8"))
    assert set(channels) == set(SOURCES) and set(services) == set(SERVICES)
    assert set(channels.values()) == {"social_organic", "direct_message", "referral", "marketplace",
                                      "outbound", "web", "other"}
    assert set(services.values()) == {"engineering", "design", "data_ai", "other"}


def test_dim_date_calendar_and_financial_year(tmp_path):
    write_auxen(tmp_path)
    build()
    assert scalar("SELECT count(*) FROM mart.dim_date") == (date(2030, 12, 31) - date(2009, 1, 1)).days + 1
    fy = lambda d: scalar(f"SELECT fiscal_year FROM mart.dim_date WHERE date_value = '{d}'")
    assert fy("2026-03-31") == "FY2025-26" and fy("2026-04-01") == "FY2026-27" and fy("2027-02-01") == "FY2026-27"
    saturday = one("SELECT is_weekend, week_start, month_name FROM mart.dim_date WHERE date_value = '2026-11-21'")
    assert saturday["is_weekend"] is True and saturday["month_name"] == "November"
    assert one("SELECT week_start FROM mart.dim_date WHERE date_value = '2026-11-22'")["week_start"] == date(2026, 11, 16)


def test_channel_and_service_dimensions_are_seeded_from_config(tmp_path):
    write_auxen(tmp_path)
    build()
    assert scalar("SELECT count(*) FROM mart.dim_channel") == 10 and scalar("SELECT count(*) FROM mart.dim_service") == 7
    assert scalar("SELECT channel_group FROM mart.dim_channel WHERE channel_code = 'whatsapp'") == "direct_message"
    assert scalar("SELECT service_family FROM mart.dim_service WHERE service_code = 'ui_ux'") == "design"
    assert scalar("SELECT hourly_rate_inr FROM mart.model_params") == RATE


def test_staging_views_add_day_counts_and_channel_group(tmp_path):
    write_auxen(tmp_path)
    build()
    row = one("SELECT days_to_qualify, days_to_proposal, days_to_close, is_decided, channel_group "
              "FROM staging.stg_leads WHERE lead_id = 'TL-0002'")
    assert (row["days_to_qualify"], row["days_to_proposal"], row["days_to_close"]) == (5, 10, 22)
    assert row["is_decided"] is True and row["channel_group"] == "direct_message"
    assert scalar("SELECT is_decided FROM staging.stg_leads WHERE lead_id = 'TL-0001'") is False


def test_lead_facts_and_reconciliations(tmp_path):
    write_auxen(tmp_path)
    build()
    assert scalar("SELECT count(*) FROM mart.fact_lead") == scalar("SELECT count(*) FROM raw.auxen_leads") == 4   # R-02
    assert scalar("SELECT sum(revenue_inr) FROM mart.fact_project") == scalar("SELECT sum(revenue_inr) FROM raw.auxen_projects") == 80000  # R-03
    linked = scalar("SELECT sum(revenue_inr) FROM raw.auxen_projects WHERE lead_id IS NOT NULL")
    assert scalar("SELECT sum(revenue_inr) FROM mart.fact_lead") == linked == 65000                                  # R-04
    assert scalar("SELECT sum(revenue_inr) FROM raw.auxen_projects WHERE lead_id IS NULL") == 15000                  # reported separately
    assert scalar("SELECT acquisition_cost_proxy_inr FROM mart.fact_lead WHERE lead_id = 'TL-0001'") == 2 * RATE + 100
    assert scalar("SELECT effort_hours_recorded FROM mart.fact_lead WHERE lead_id = 'TL-0002'") is False
    assert scalar("SELECT created_date_key FROM mart.fact_lead WHERE lead_id = 'TL-0001'") == 20260110
    assert scalar("SELECT client_key FROM mart.fact_lead WHERE lead_id = 'TL-0002'") == 1
    assert scalar("SELECT client_key IS NULL FROM mart.fact_lead WHERE lead_id = 'TL-0001'") is True


def test_lead_stages(tmp_path):
    write_auxen(tmp_path)
    build()
    with get_engine().connect() as conn:
        stages = {}
        for lead_id, stage in conn.execute(text("SELECT lead_id, stage FROM mart.fact_lead_stage ORDER BY lead_id, stage_order")):
            stages.setdefault(lead_id, []).append(stage)
    assert stages == {"TL-0001": ["lead"], "TL-0002": ["lead", "qualified", "proposal", "won"],
                      "TL-0003": ["lead", "lost"], "TL-0004": ["lead", "won"]}
    assert scalar("SELECT entered_date FROM mart.fact_lead_stage WHERE lead_id = 'TL-0002' AND stage = 'proposal'") == date(2026, 1, 20)


def test_client_dimension(tmp_path):
    write_auxen(tmp_path)
    build()
    c1 = one("SELECT client_key, projects_count, total_revenue_inr, is_repeat, first_won_date FROM mart.dim_client WHERE client_id = 'TC-001'")
    assert (c1["client_key"], c1["projects_count"], c1["total_revenue_inr"], c1["is_repeat"]) == (1, 2, 35000, True)
    assert c1["first_won_date"] == date(2026, 2, 1)
    c3 = one("SELECT projects_count, is_repeat, first_won_date FROM mart.dim_client WHERE client_id = 'TC-003'")
    assert (c3["projects_count"], c3["is_repeat"], c3["first_won_date"]) == (1, False, date(2026, 3, 5))  # no lead: first project start


def test_project_finance_keeps_unknown_costs_unknown(tmp_path):
    write_auxen(tmp_path)
    build()
    p1 = one("SELECT * FROM mart.fact_project WHERE project_id = 'TP-0001'")
    assert p1["costs_recorded"] is True and p1["total_direct_cost_inr"] == 1500 and p1["gross_profit_inr"] == 23500
    assert p1["gross_margin_pct"] == Decimal("94.0") and p1["roi_pct"] == Decimal("1566.7")
    assert p1["effective_hourly_rate_inr"] == 1000 and p1["hours_error_pct"] == Decimal("25.0")
    assert p1["labour_cost_proxy_inr"] == 25 * RATE and p1["profit_after_labour_inr"] == 23500 - 25 * RATE
    assert p1["start_date_key"] == 20260202
    for pid in ("TP-0002", "TP-0003"):   # an all-empty cost row, and no cost row at all: both unknown
        p = one(f"SELECT costs_recorded, total_direct_cost_inr, gross_profit_inr, roi_pct, profit_after_labour_inr FROM mart.fact_project WHERE project_id = '{pid}'")
        assert p["costs_recorded"] is False and p["total_direct_cost_inr"] is None and p["gross_profit_inr"] is None
        assert p["roi_pct"] is None and p["profit_after_labour_inr"] is None
    assert one("SELECT effective_hourly_rate_inr, hours_error_pct FROM mart.fact_project WHERE project_id = 'TP-0002'") == {
        "effective_hourly_rate_inr": None, "hours_error_pct": None}


def test_unknown_service_text_goes_to_other_but_keeps_the_original_text(tmp_path):
    write_auxen(tmp_path)
    build()
    row = one("SELECT d.service_code, f.service_type FROM mart.fact_project f JOIN mart.dim_service d USING (service_key) WHERE f.project_id = 'TP-0003'")
    assert row["service_code"] == "other" and row["service_type"] == "Instagram Handling"
    assert scalar("SELECT d.service_code FROM mart.fact_project f JOIN mart.dim_service d USING (service_key) WHERE f.project_id = 'TP-0004'") == "web_dev"


def test_post_rates(tmp_path):
    write_auxen(tmp_path)
    build()
    p1 = one("SELECT save_share_rate, like_rate, comment_rate FROM mart.fact_post WHERE post_id = 'TIG-0001'")
    assert (p1["save_share_rate"], p1["like_rate"], p1["comment_rate"]) == (Decimal("0.0500"), Decimal("0.1000"), Decimal("0.0050"))
    p2 = one("SELECT save_share_rate, like_rate, comment_rate FROM mart.fact_post WHERE post_id = 'TIG-0002'")
    assert p2 == {"save_share_rate": None, "like_rate": None, "comment_rate": None}


def test_retail_marts_and_reconciliation_r07(tmp_path):
    write_auxen(tmp_path)
    assert ingest_retail(1, retail_folder(tmp_path)).status == "loaded"
    result = build()
    assert result.counts["fact_sales_line"] == 10 and result.counts["fact_invoice"] == 9
    assert (result.counts["dim_customer"], result.counts["dim_product"], result.counts["dim_country"]) == (3, 8, 2)
    # R-07: net revenue in the facts equals net revenue of the sale and return lines in staging
    assert scalar("SELECT sum(line_amount) FROM mart.fact_sales_line") == scalar(
        "SELECT sum(line_amount) FROM staging.stg_retail_lines WHERE line_class IN ('sale', 'return')")
    assert float(scalar("SELECT round(sum(line_amount), 2) FROM mart.fact_sales_line")) == 305.44
    assert scalar("SELECT count(*) FROM mart.fact_sales_line WHERE customer_key IS NULL") == 1
    assert scalar("SELECT count(*) FROM mart.fact_sales_line WHERE is_return") == 2
    assert scalar("SELECT canonical_description FROM mart.dim_product WHERE stock_code = '22041'") == "RECORD FRAME"
    assert scalar("SELECT count(*) FROM mart.dim_country WHERE country_name = 'Unknown'") == 1
    inv = one("SELECT invoice_amount, line_count FROM mart.fact_invoice WHERE invoice_no = '489434'")
    assert (inv["invoice_amount"], inv["line_count"]) == (Decimal("164.4"), 2)
    assert scalar("SELECT first_order_date FROM mart.dim_customer WHERE customer_id = '13085'") == date(2009, 12, 1)
    assert scalar("SELECT primary_country FROM mart.dim_customer WHERE customer_id = '13085'") == "United Kingdom"
    assert scalar("SELECT count(*) FROM mart.dim_customer WHERE customer_id = '12346'") == 0  # only on non-product lines


def test_rebuild_gives_the_same_result(tmp_path):
    write_auxen(tmp_path)
    ingest_retail(1, retail_folder(tmp_path))
    first = build().counts
    key = scalar("SELECT client_key FROM mart.dim_client WHERE client_id = 'TC-002'")
    assert build().counts == first
    assert scalar("SELECT client_key FROM mart.dim_client WHERE client_id = 'TC-002'") == key == 2


def test_build_without_retail_data_skips_and_removes_old_retail_marts(tmp_path):
    write_auxen(tmp_path)
    ingest_retail(1, retail_folder(tmp_path))
    build()
    assert scalar("SELECT to_regclass('mart.fact_sales_line') IS NOT NULL") is True
    with get_engine().begin() as conn:
        conn.execute(text("DROP TABLE staging.stg_retail_lines"))
    result = build()
    assert "retail marts skipped" in result.message and "fact_lead" in result.counts
    assert scalar("SELECT to_regclass('mart.fact_sales_line') IS NULL") is True


def test_missing_channel_in_config_is_a_readable_error(tmp_path, monkeypatch):
    write_auxen(tmp_path)
    channels = yaml.safe_load(marts.CHANNELS_PATH.read_text(encoding="utf-8"))
    del channels["whatsapp"]
    bad = tmp_path / "channels.yaml"
    bad.write_text(yaml.safe_dump(channels), encoding="utf-8")
    monkeypatch.setattr(marts, "CHANNELS_PATH", bad)
    with pytest.raises(marts.MartBuildError, match="whatsapp"):
        build()


def test_pipeline_step_logs_the_run(tmp_path):
    write_auxen(tmp_path)
    assert main(["build-marts"]) == 0
    row = one("SELECT status, message FROM ops.pipeline_run WHERE step = 'build-marts' ORDER BY run_id DESC LIMIT 1")
    assert row["status"] == "success" and "fact_lead 4" in row["message"]