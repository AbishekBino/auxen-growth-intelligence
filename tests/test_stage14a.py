"""Stage 14a tests: KPI alerts saved to ops.kpi_alert_log. All data is SYNTHETIC; expected numbers are worked out by hand."""
from decimal import Decimal

import pytest
from sqlalchemy import text

from auxen_growth import pipeline
from auxen_growth.db import get_engine
from auxen_growth.quality import kpi_alerts
from test_stage4 import lead, project
from test_stage7 import load_leads, rows, scalar

pytestmark = pytest.mark.usefixtures("clean_db")


@pytest.fixture(autouse=True)
def empty_alert_log():
    with get_engine().begin() as conn:
        conn.execute(text("DELETE FROM ops.kpi_alert_log"))


def drop_fixture():
    """20 leads in the earlier 28 days, 14 in the latest 28 days: a 30% drop with enough data."""
    leads = [lead(100 + i, created_date="2026-05-20") for i in range(20)]
    leads += [lead(200 + i, created_date="2026-06-10") for i in range(13)] + [lead(300, created_date="2026-06-30")]
    return leads


def logged(run_id):
    return {r["metric"]: r for r in rows(f"SELECT * FROM ops.kpi_alert_log WHERE run_id = {run_id}")}


def test_a_big_drop_with_enough_leads_is_logged_as_fired(tmp_path):  # T-17 through the module
    load_leads(tmp_path, drop_fixture())
    summary = kpi_alerts.evaluate(7)
    assert summary.status == "success" and summary.checked == 3 and summary.fired == ["leads_28d_change_pct"]
    row = logged(7)["leads_28d_change_pct"]
    assert (row["current_value"], row["previous_value"], row["threshold"], row["n"], row["fired"]) == (14, 20, -15, 20, True)
    assert "FIRED: leads_28d_change_pct" in summary.message


def test_too_few_leads_is_logged_but_does_not_fire(tmp_path):  # T-17: fires only when n >= alert_min_n
    leads = [lead(100 + i, created_date="2026-05-20") for i in range(5)]
    leads += [lead(200 + i, created_date="2026-06-10") for i in range(2)] + [lead(300, created_date="2026-06-30")]
    load_leads(tmp_path, leads)
    summary = kpi_alerts.evaluate(8)
    assert summary.fired == [] and summary.message.endswith("none fired")
    row = logged(8)["leads_28d_change_pct"]
    assert row["n"] == 5 and row["fired"] is False          # -40% is below the threshold but 5 leads is below min_n 10


def test_running_the_same_run_again_does_not_duplicate_rows(tmp_path):
    load_leads(tmp_path, drop_fixture())
    kpi_alerts.evaluate(9)
    kpi_alerts.evaluate(9)
    assert scalar("SELECT count(*) FROM ops.kpi_alert_log WHERE run_id = 9") == 3
    kpi_alerts.evaluate(10)
    assert scalar("SELECT count(*) FROM ops.kpi_alert_log") == 6      # a new run keeps its own history


def test_no_active_thresholds_is_a_skip_not_a_crash(tmp_path):
    load_leads(tmp_path, drop_fixture())
    with get_engine().begin() as conn:
        conn.execute(text("UPDATE ops.kpi_threshold SET active = false"))
    summary = kpi_alerts.evaluate(11)
    assert summary.status == "skipped" and "no active thresholds" in summary.message
    assert scalar("SELECT count(*) FROM ops.kpi_alert_log") == 0


def test_the_pipeline_step_runs_and_a_fired_alert_is_not_a_failure(tmp_path):
    load_leads(tmp_path, drop_fixture())
    assert pipeline.main(["kpi-alerts"]) == 0
    (run,) = rows("SELECT * FROM ops.pipeline_run WHERE step = 'kpi-alerts'")
    assert run["status"] == "success" and "FIRED: leads_28d_change_pct" in run["message"]
    assert scalar("SELECT count(*) FROM ops.kpi_alert_log WHERE fired") == 1


def test_kpi_tree_leads_times_win_rate_times_deal_value_equals_cohort_revenue(tmp_path):  # T-19
    # 4 leads in one channel, 2 won; the won leads' projects pay 25,000 and 35,000 -> cohort revenue 60,000
    leads = [lead(1, outcome="won", outcome_date="2026-02-01", client_id="TC-001"),
             lead(2, outcome="won", outcome_date="2026-02-03", client_id="TC-002"),
             lead(3), lead(4)]
    projects = [project(1, lead_id="TL-0001", client_id="TC-001", revenue_inr="25000"),
                project(2, lead_id="TL-0002", client_id="TC-002", revenue_inr="35000")]
    load_leads(tmp_path, leads, projects)
    (row,) = rows("SELECT * FROM mart.v_channel_scorecard")
    assert (row["leads"], row["won"], row["revenue_inr"]) == (4, 2, 60000)
    win_rate = Decimal(row["won"]) / row["leads"]                     # exact fraction, not the rounded percent
    assert Decimal(row["leads"]) * win_rate * row["avg_deal_value_inr"] == row["revenue_inr"]
