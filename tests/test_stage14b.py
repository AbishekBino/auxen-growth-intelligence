"""Stage 14b tests: the KPI snapshot and the KPI dictionary. All data is SYNTHETIC; expected numbers are worked out by hand."""
import re
from decimal import Decimal

import pytest
from sqlalchemy import text

from auxen_growth import pipeline
from auxen_growth.config import ROOT
from auxen_growth.db import get_engine
from auxen_growth.ingest.retail import ingest_retail
from auxen_growth.report import snapshot
from test_stage6 import build, retail_folder, write_auxen
from test_stage7 import by, rows, scalar
from auxen_growth.ingest.auxen_files import ingest_all

pytestmark = pytest.mark.usefixtures("clean_db")


@pytest.fixture(autouse=True)
def empty_snapshot():
    snapshot.db.run_sql_file(snapshot.SQL_FILE)
    with get_engine().begin() as conn:
        conn.execute(text("DELETE FROM mart.kpi_snapshot"))


def load_auxen(tmp_path):
    write_auxen(tmp_path)
    assert not ingest_all(1, tmp_path).aborted
    build()


def snap(run_id, scope):
    return by(f"SELECT * FROM mart.kpi_snapshot WHERE run_id = {run_id} AND scope = '{scope}'", "kpi")


def test_auxen_snapshot_matches_hand_calculation(tmp_path):
    # write_auxen: 4 leads (2 won, 1 lost, 1 open), 1 qualified; projects 25,000 + 40,000 are linked to won leads,
    # 5,000 + 10,000 are not linked; only project 1 has costs (500 + 1,000 = 1,500)
    load_auxen(tmp_path)
    result = snapshot.write_snapshot(21)
    assert result.status == "success" and "auxen" in result.scopes and "retail" not in result.scopes
    k = snap(21, "auxen")
    assert (k["leads"]["value"], k["leads"]["n"]) == (4, 4)
    assert (k["qualified_rate_pct"]["value"], k["win_rate_pct"]["value"]) == (Decimal("25.0"), Decimal("50.0"))
    assert (k["decided_win_rate_pct"]["value"], k["decided_win_rate_pct"]["n"]) == (Decimal("66.7"), 3)
    assert k["cohort_revenue_inr"]["value"] == 65000 and k["booked_revenue_inr"]["value"] == 80000
    assert k["avg_deal_value_inr"]["value"] == Decimal("32500.00") and k["revenue_per_lead_inr"]["value"] == Decimal("16250.00")
    assert k["median_days_to_close"]["value"] == Decimal("36.0")           # 22 and 50 days
    assert (k["repeat_client_rate_pct"]["value"], k["repeat_client_rate_pct"]["n"]) == (Decimal("33.3"), 3)
    assert (k["gross_margin_pct"]["value"], k["gross_margin_pct"]["n"]) == (Decimal("94.0"), 1)   # (25,000 - 1,500) / 25,000
    assert (k["save_share_rate_pct"]["value"], k["save_share_rate_pct"]["n"]) == (Decimal("5.0"), 1)  # (40 + 10) / 1,000


def test_snapshot_date_comes_from_the_data_not_the_clock(tmp_path):
    load_auxen(tmp_path)
    snapshot.write_snapshot(22)
    assert str(scalar("SELECT DISTINCT snapshot_date FROM mart.kpi_snapshot WHERE run_id = 22")) == "2026-03-10"   # latest project start


def test_snapshot_numbers_match_the_views_the_dashboards_use(tmp_path):  # the T-26 idea: every figure traces to the warehouse
    load_auxen(tmp_path)
    snapshot.write_snapshot(23)
    k = snap(23, "auxen")
    (card,) = rows("SELECT SUM(leads) AS leads, SUM(revenue_inr) AS revenue FROM mart.v_channel_scorecard")
    assert k["leads"]["value"] == card["leads"] and k["cohort_revenue_inr"]["value"] == card["revenue"]
    assert k["booked_revenue_inr"]["value"] == scalar("SELECT SUM(booked_revenue_inr) FROM mart.v_monthly_booked_revenue")
    assert k["repeat_client_rate_pct"]["value"] == scalar("SELECT repeat_rate_pct FROM mart.v_repeat_clients")


def test_retail_snapshot_matches_the_retail_kpi_view(tmp_path):
    ingest_retail(1, retail_folder(tmp_path))
    build()
    result = snapshot.write_snapshot(24)
    assert result.status == "success" and set(result.scopes) == {"retail"}
    (view,) = rows("SELECT * FROM mart.v_retail_kpis")
    k = snap(24, "retail")
    assert (k["net_revenue_gbp"]["value"], k["orders"]["value"], k["active_customers"]["value"]) == (
        view["net_revenue"], view["orders"], view["active_customers"])
    assert k["aov_gbp"]["value"] == view["aov"] and k["return_rate_pct"]["value"] == view["return_rate_pct"]


def test_a_rate_with_no_denominator_is_empty_not_zero(tmp_path):
    ingest_retail(1, retail_folder(tmp_path))
    build()                                                  # no Auxen data at all
    result = snapshot.write_snapshot(25)
    assert "auxen" not in result.scopes and "skipped" in result.message and "auxen" in result.message


def test_running_again_replaces_this_run_but_keeps_history(tmp_path):
    load_auxen(tmp_path)
    snapshot.write_snapshot(30)
    snapshot.write_snapshot(30)
    first = scalar("SELECT count(*) FROM mart.kpi_snapshot WHERE run_id = 30")
    assert first == 12
    snapshot.write_snapshot(31)
    assert scalar("SELECT count(*) FROM mart.kpi_snapshot") == 24


def test_pipeline_step_runs(tmp_path):
    load_auxen(tmp_path)
    assert pipeline.main(["snapshot"]) == 0
    (run,) = rows("SELECT * FROM ops.pipeline_run WHERE step = 'snapshot'")
    assert run["status"] == "success" and "12 KPI(s) written for auxen" in run["message"]


def test_every_snapshot_kpi_is_defined_in_the_kpi_dictionary():
    doc = (ROOT / "docs" / "kpi_dictionary.md").read_text(encoding="utf-8")
    documented = set(re.findall(r"\| `([a-z0-9_]+)` \|", doc))
    zero_row = dict.fromkeys(("leads qualified won decided cohort_revenue won_revenue won_with_days median_close projects booked_revenue "
                              "costed profit costed_revenue clients repeat_rate_pct posts saved_shared reach").split(), 0)
    zero_row["median_close"] = None
    auxen = {k for k, _, _ in snapshot.auxen_rows(zero_row)}
    retail = {k for k, _, _ in snapshot.retail_rows({"net_revenue": 0, "orders": 0, "active_customers": 0, "aov": 0, "return_rate_pct": 0})}
    assert (auxen | retail) <= documented, f"not in docs/kpi_dictionary.md: {sorted((auxen | retail) - documented)}"
