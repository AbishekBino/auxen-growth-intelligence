"""Stage 16a tests: the Power BI measures, theme, verification queries and the compare tool. Data is SYNTHETIC; numbers are worked out by hand."""
import json
import re

import pytest
import yaml
from sqlalchemy import text

from auxen_growth.config import ROOT
from auxen_growth.db import get_engine
from auxen_growth.ingest.auxen_files import ingest_all
from auxen_growth.report import powerbi_checks as pc, snapshot
from test_stage6 import build, write_auxen

DIR = ROOT / "dashboard" / "powerbi_auxen"
DAX = (DIR / "measures.dax").read_text(encoding="utf-8")

pytestmark = pytest.mark.usefixtures("clean_db")


@pytest.fixture
def loaded(tmp_path):
    write_auxen(tmp_path)
    assert not ingest_all(1, tmp_path).aborted
    build()


def test_parse_measures_reads_names_and_multiline_blocks():
    m = pc.parse_measures("-- c\nA = COUNTROWS(t)\n\nB = VAR x = 1\n  RETURN x + [A]\n\nnot a measure line")
    assert list(m) == ["A", "B"] and m["B"] == "VAR x = 1 RETURN x + [A]"


def test_every_column_in_measures_dax_exists_in_the_warehouse():
    result = pc.check_dax(DAX, pc.warehouse_columns())
    assert result.problems == [] and len(result.measures) >= 30


def test_checker_catches_a_bad_column_and_a_bad_measure():
    result = pc.check_dax("A = SUM(fact_lead[nope])\n\nB = [Missing] + 1", pc.warehouse_columns())
    assert any("fact_lead[nope]" in p for p in result.problems) and any("[Missing]" in p for p in result.problems)


def test_the_blueprint_measures_are_all_defined():
    names = set(pc.parse_measures(DAX))
    for needed in ["Leads", "Qualified Leads", "Won Deals", "Lost Deals", "Win Rate", "Decided Win Rate", "Cohort Revenue INR",
                   "Avg Deal Value", "KPI Tree Check", "Median Days to Close", "Leads MoM %", "Leads Rolling 3M", "Gross Profit INR",
                   "Gross Margin %", "Cost per Won Deal", "Sufficient n"]:
        assert needed in names


def test_no_measure_uses_today_and_no_year_on_year_on_auxen():
    code = "\n".join(ln for ln in DAX.splitlines() if not ln.strip().startswith("--"))
    assert "TODAY()" not in code and "NOW()" not in code and "SAMEPERIODLASTYEAR" not in code


def test_dax_small_n_constant_equals_the_gate_in_config():
    gate = yaml.safe_load((ROOT / "config" / "gates.yaml").read_text(encoding="utf-8"))
    value = gate["comparison_min_n"] if "comparison_min_n" in gate else gate["gates"]["comparison_min_n"]
    value = value["value"] if isinstance(value, dict) else value
    assert f"[Leads] >= {value}" in DAX


def test_export_cards_use_the_snapshot_kpi_names():
    names = set(re.findall(r'"kpi", "(\w+)"', (DIR / "export_cards.dax").read_text(encoding="utf-8")))
    snapshot_names = {k for k, _, _ in snapshot.auxen_rows(dict.fromkeys(
        ["leads", "qualified", "won", "decided", "cohort_revenue", "won_revenue", "won_with_days", "median_close", "projects",
         "booked_revenue", "costed", "profit", "costed_revenue", "clients", "repeat_rate_pct", "posts", "saved_shared", "reach"], 0))}
    assert len(names) == 10 and names <= snapshot_names


def test_theme_is_valid_json_with_colours():
    theme = json.loads((DIR / "theme.json").read_text(encoding="utf-8"))
    assert theme["name"] and all(re.fullmatch(r"#[0-9A-Fa-f]{6}", c) for c in theme["dataColors"])


def test_every_verification_query_runs(loaded):
    queries = [q for q in re.split(r";\s*\n", (DIR / "verification.sql").read_text(encoding="utf-8")) if "SELECT" in q]
    assert len(queries) == 12
    with get_engine().connect() as conn:
        for q in queries:
            conn.execute(text(q)).fetchall()


def test_expected_values_match_hand_calculation(loaded):
    v = pc.expected_values()
    assert v["leads"][0] == 4 and v["qualified_rate_pct"][0] == 25.0 and v["win_rate_pct"][0] == 50.0
    assert v["cohort_revenue_inr"][0] == 65000 and v["avg_deal_value_inr"][0] == 32500
    assert 4 * 0.5 * float(v["avg_deal_value_inr"][0]) == float(v["cohort_revenue_inr"][0])      # the KPI tree closes
    assert float(v["median_days_to_close"][0]) == 36.0 and float(v["gross_margin_pct"][0]) == 94.0


def test_compare_accepts_matching_values_and_flags_a_difference(loaded, tmp_path):
    exp = pc.expected_values()
    good = tmp_path / "good.csv"
    good.write_text("kpi,value\nleads,4\ncohort_revenue_inr,\"65,000\"\ngross_margin_pct,94.0\n", encoding="utf-8")
    assert all(r[3] == "OK" for r in pc.compare(good, exp))
    bad = tmp_path / "bad.csv"
    bad.write_text("kpi,value\nleads,5\nmystery,1\n", encoding="utf-8")
    assert [r[3] for r in pc.compare(bad, exp)] == ["DIFF", "not a known KPI"]


def test_compare_rejects_a_file_without_the_right_columns(loaded, tmp_path):
    f = tmp_path / "x.csv"
    f.write_text("a,b\n1,2\n", encoding="utf-8")
    with pytest.raises(ValueError):
        pc.compare(f, pc.expected_values())
