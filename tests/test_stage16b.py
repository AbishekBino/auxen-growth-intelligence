"""Stage 16b tests: Retail Power BI measures, forecast export files, verification queries, retail compare. All data is SYNTHETIC."""
import json
import re

import numpy as np
import pandas as pd
import pytest
import yaml
from sqlalchemy import text

from auxen_growth.analytics import retail_forecast as forecast
from auxen_growth.analytics.retail_data import load_sales_lines
from auxen_growth.config import ROOT
from auxen_growth.db import get_engine
from auxen_growth.ingest.retail import ingest_retail
from auxen_growth.report import powerbi_checks as pc, powerbi_forecast as pf
from auxen_growth.transform import marts
from retail_synth import write_synthetic_retail

DIR = ROOT / "dashboard" / "powerbi_retail"
DAX = (DIR / "measures.dax").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def retail_db(tmp_path_factory):
    engine = get_engine()
    with engine.begin() as conn:
        assert conn.execute(text("SELECT current_database()")).scalar() == "auxen_growth_test"
        conn.execute(text("TRUNCATE raw.auxen_project_costs, raw.auxen_projects, raw.auxen_posts, raw.auxen_leads, "
                          "raw.retail_transactions, ops.file_load_log, ops.rejected_records, ops.record_change_log, "
                          "ops.pipeline_run, ops.dq_result RESTART IDENTITY CASCADE"))
        conn.execute(text("DROP TABLE IF EXISTS staging.stg_retail_lines"))
        conn.execute(text("DELETE FROM ops.cleaning_log"))
    folder = tmp_path_factory.mktemp("synthetic_retail_16b")
    write_synthetic_retail(folder / "retail_synthetic.csv")
    assert ingest_retail(1, folder).status == "loaded"
    assert marts.build_marts(1).status == "success"
    return engine


def monthly(values, start="2009-12-01", partial_last=False):
    months = pd.date_range(start, periods=len(values), freq="MS")
    return pd.DataFrame({"month": months, "net_revenue": values, "is_partial_month": [False] * (len(values) - 1) + [partial_last]})


SEASONAL_24 = list((100 + 10 * np.arange(24)) * np.tile([1.0, 0.9, 0.95, 1.0, 1.05, 1.0, 0.95, 1.0, 1.1, 1.3, 1.6, 1.9], 2))


# ---------- the DAX text ----------

def test_every_column_in_retail_measures_exists(retail_db):
    result = pc.check_dax(DAX, pc.warehouse_columns("retail"))
    assert result.problems == [] and len(result.measures) >= 25


def test_checker_catches_a_missing_retail_column(retail_db):
    result = pc.check_dax("A = SUM(fact_sales_line[nope])\n\nB = SUM(forecast_chart[nope])", pc.warehouse_columns("retail"))
    assert len(result.problems) == 2


def test_the_blueprint_retail_measures_are_defined():
    names = set(pc.parse_measures(DAX))
    for needed in ["Net Revenue", "Orders", "AOV", "Active Customers", "Repeat Customer Rate", "Cohort Retention %", "Revenue MoM %",
                   "Revenue YoY %", "Revenue YTD", "Revenue Rolling 3M", "Return Rate %"]:
        assert needed in names


def test_retail_dax_never_uses_the_clock_and_counts_customers_without_blanks():
    code = "\n".join(ln for ln in DAX.splitlines() if not ln.strip().startswith("--"))
    assert "TODAY()" not in code and "NOW()" not in code
    assert "DISTINCTCOUNTNOBLANK(fact_sales_line[customer_key])" in code      # guests (no customer id) must not count as a customer


def test_rfm_gate_constant_equals_config():
    gate = yaml.safe_load((ROOT / "config" / "gates.yaml").read_text(encoding="utf-8"))
    assert f"[Segment Customers] >= {gate['rfm_min_clients']}" in DAX


def test_export_cards_names_are_known_kpis(retail_db):
    names = set(re.findall(r'"kpi", "(\w+)"', (DIR / "export_cards.dax").read_text(encoding="utf-8")))
    assert names and names == set(pc.expected_values("retail"))


def test_theme_is_valid_json():
    theme = json.loads((DIR / "theme.json").read_text(encoding="utf-8"))
    assert theme["name"] and len(theme["dataColors"]) >= 6


def test_every_retail_verification_query_runs(retail_db):
    queries = [q for q in re.split(r";\s*\n", (DIR / "verification.sql").read_text(encoding="utf-8")) if "SELECT" in q]
    assert len(queries) == 8
    with retail_db.connect() as conn:
        for q in queries:
            conn.execute(text(q)).fetchall()


# ---------- expected values and compare ----------

def test_expected_retail_values_match_an_independent_pandas_calculation(retail_db):
    lines = load_sales_lines(retail_db)
    v = pc.expected_values("retail")
    sales, returns = lines[~lines["is_return"]], lines[lines["is_return"]]
    assert float(v["net_revenue_gbp"][0]) == pytest.approx(lines["amount_e4"].sum() / 10000, abs=0.01)
    assert v["orders"][0] == sales["invoice_no"].nunique()
    assert v["active_customers"][0] == sales["customer_key"].dropna().nunique()
    gross = sales["amount_e4"].sum() / 10000
    assert float(v["aov_gbp"][0]) == pytest.approx(gross / sales["invoice_no"].nunique(), abs=0.01)
    assert float(v["return_rate_pct"][0]) == pytest.approx(100 * -returns["amount_e4"].sum() / 10000 / gross, abs=0.06)
    per = sales.dropna(subset=["customer_key"]).groupby("customer_key")["invoice_no"].nunique()
    assert float(v["repeat_customer_rate_pct"][0]) == pytest.approx(100 * (per >= 2).mean(), abs=0.06)


def test_compare_retail_file(retail_db, tmp_path):
    exp = pc.expected_values("retail")
    good = tmp_path / "good.csv"
    good.write_text("kpi,value\n" + "\n".join(f'{k},"{v[0]:,}"' for k, v in exp.items()) + "\n", encoding="utf-8")
    assert all(r[3] == "OK" for r in pc.compare(good, exp))
    bad = tmp_path / "bad.csv"
    bad.write_text("kpi,value\norders,1\n", encoding="utf-8")
    assert pc.compare(bad, exp)[0][3] == "DIFF"


def test_unknown_scope_is_refused():
    with pytest.raises(ValueError):
        pc.expected_values("nope")


# ---------- forecast files ----------

def test_forecast_files_have_history_plus_three_forecast_months(tmp_path):
    result = forecast.run_forecast(monthly(SEASONAL_24 + [5.0], partial_last=True))
    assert result.status == "ok"
    chart, metrics = pf.build_tables(result)
    assert list(chart.columns) == pf.CHART_COLUMNS and list(metrics.columns) == pf.METRIC_COLUMNS
    assert (chart["row_type"] == "actual").sum() == 24 and (chart["row_type"] == "forecast").sum() == 3
    fut = chart[chart["row_type"] == "forecast"]
    assert fut["month"].tolist() == ["2011-12-01", "2012-01-01", "2012-02-01"]      # the partial month is dropped, so forecast starts there
    assert fut[["forecast", "low", "high", "baseline_forecast"]].notna().all().all() and (fut["low"] <= fut["high"]).all()
    assert chart[chart["row_type"] == "actual"][["forecast", "low", "high"]].isna().all().all()
    assert metrics["recommended"].sum() == 1 and metrics.loc[metrics["recommended"], "model"].iloc[0] == result.best_model
    paths = pf.write_files(result, tmp_path)
    assert [p.name for p in paths] == [pf.CHART_FILE, pf.METRICS_FILE] and all(p.stat().st_size > 0 for p in paths)
    assert list(pd.read_csv(paths[0]).columns) == pf.CHART_COLUMNS


def test_no_files_when_the_gate_fails(tmp_path):
    result = forecast.run_forecast(monthly(SEASONAL_24[:23]))
    assert result.status == "insufficient"
    with pytest.raises(ValueError):
        pf.build_tables(result)
    with pytest.raises(ValueError):
        pf.write_files(result, tmp_path)
    assert list(tmp_path.iterdir()) == []
