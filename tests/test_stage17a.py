"""Stage 17a tests: the Tableau extracts and their privacy check. All data is SYNTHETIC; numbers are worked out by hand."""
import csv

import pandas as pd
import pytest
from sqlalchemy import text

from auxen_growth.db import get_engine
from auxen_growth.ingest.auxen_files import ingest_all
from auxen_growth.ingest.retail import ingest_retail
from auxen_growth.report import make_tableau_extracts as mte, powerbi_checks as pc
from auxen_growth.transform import marts
from retail_synth import write_synthetic_retail
from test_stage6 import build, write_auxen

pytestmark = pytest.mark.usefixtures("clean_db")


def read(folder, name):
    return pd.read_csv(folder / name, keep_default_na=False)


# ---------- pure grouping rules ----------

def test_small_groups_are_merged_and_the_merged_group_is_checked_again():
    df = pd.DataFrame({"service": ["web", "design", "ai", "data", "other"], "projects": [5, 3, 2, 1, 1], "revenue_inr": [50.0, 30.0, 20.0, 10.0, 10.0]})
    out = mte.merge_small_groups(df, "service", "projects", "revenue_inr")
    assert out["service"].tolist() == ["web", mte.OTHER, "design"] and out["projects"].tolist() == [5, 4, 3]
    assert out["revenue_inr"].tolist() == [50.0, 40.0, 30.0] and not out["revenue_hidden_small_n"].any()
    tiny = mte.merge_small_groups(df.iloc[[0, 3, 4]].reset_index(drop=True), "service", "projects", "revenue_inr")
    other = tiny[tiny["service"] == mte.OTHER].iloc[0]                       # 1 + 1 = 2 projects, still below 3
    assert other["projects"] == 2 and pd.isna(other["revenue_inr"]) and bool(other["revenue_hidden_small_n"])


def test_revenue_is_hidden_when_fewer_than_three_deals_stand_behind_it():
    df = pd.DataFrame({"won": [0, 2, 3], "rev": [0.0, 65000.0, 90000.0]})
    out = mte.hide_small_revenue(df, "won", "rev")
    assert out["revenue_hidden_small_n"].tolist() == [True, True, False]
    assert pd.isna(out["rev"].iloc[0]) and pd.isna(out["rev"].iloc[1]) and out["rev"].iloc[2] == 90000.0


# ---------- Auxen files from the database ----------

@pytest.fixture
def auxen_out(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    write_auxen(src)
    build()
    out = tmp_path / "extracts"
    result = mte.build_extracts(out)
    assert any(s.startswith("retail") for s in result.skipped)
    return out, result


def test_auxen_files_match_hand_calculation(auxen_out):
    out, result = auxen_out
    assert set(result.written) == {"auxen_kpis.csv", "auxen_funnel.csv", "auxen_monthly_trend.csv", "auxen_revenue_by_service.csv"}
    funnel = read(out, "auxen_funnel.csv")
    assert funnel["stage"].tolist() == ["Lead", "Qualified", "Proposal sent", "Won"] and funnel["leads"].tolist() == [4, 1, 1, 2]
    assert funnel["share_of_leads_pct"].tolist() == [100.0, 25.0, 25.0, 50.0]
    kpis = read(out, "auxen_kpis.csv").set_index("kpi")
    assert kpis.loc["leads", "value"] == 4 and kpis.loc["decided_win_rate_pct", "value"] == 66.7
    assert kpis.loc["leads", "sufficient_n"] == False and kpis.loc["leads", "as_of"] == "2026-03-10"      # noqa: E712
    month = read(out, "auxen_monthly_trend.csv")
    assert len(month) == 1 and month.loc[0, "month"] == "2026-01-01"
    assert (month.loc[0, "leads"], month.loc[0, "won"], month.loc[0, "lost"], month.loc[0, "decided"]) == (4, 2, 1, 3)
    assert month.loc[0, "decided_win_rate_pct"] == 66.7
    assert month.loc[0, "cohort_revenue_inr"] == "" and month.loc[0, "revenue_hidden_small_n"] == True   # 2 won deals < 3  # noqa: E712


def test_every_service_has_one_project_so_all_merge_into_one_group(auxen_out):
    out, _ = auxen_out
    svc = read(out, "auxen_revenue_by_service.csv")
    assert svc["service"].tolist() == [mte.OTHER] and svc.loc[0, "projects"] == 4
    assert svc.loc[0, "revenue_inr"] == 80000 and svc.loc[0, "share_pct"] == 100.0 and svc.loc[0, "revenue_hidden_small_n"] == False  # noqa: E712


def test_built_auxen_files_pass_the_privacy_check_and_no_id_values_appear(auxen_out):
    out, _ = auxen_out
    assert mte.check_extracts(out) == []
    text_all = " ".join((out / n).read_text(encoding="utf-8") for n in mte.FILES if (out / n).exists())
    for needle in ["TL-0", "TC-0", "TP-0", "@"]:
        assert needle not in text_all


# ---------- retail files ----------

def test_retail_files_are_totals_and_match_the_sql_values(tmp_path):
    folder = tmp_path / "retail"
    folder.mkdir()
    write_synthetic_retail(folder / "retail_synthetic.csv")
    assert ingest_retail(1, folder).status == "loaded"
    assert marts.build_marts(1).status == "success"
    out = tmp_path / "extracts"
    result = mte.build_extracts(out)
    assert set(result.written) == {n for n in mte.FILES if n.startswith("retail_")} and any(s.startswith("auxen") for s in result.skipped)
    kpis = read(out, "retail_kpis.csv").set_index("kpi")
    expected = pc.expected_values("retail")
    assert set(kpis.index) == set(expected)
    for k, (v, _n) in expected.items():
        assert float(kpis.loc[k, "value"]) == pytest.approx(float(v), abs=0.01)
    monthly = read(out, "retail_monthly_revenue.csv")
    assert len(monthly) == 25 and monthly["is_partial_month"].astype(str).tolist()[-1] == "True"
    assert mte.check_extracts(out) == []
    assert "invoice" not in " ".join((out / "retail_country_revenue.csv").read_text().split("\n")[0:1]).lower()


# ---------- the privacy check itself ----------

def write(folder, name, header, rows):
    folder.mkdir(exist_ok=True)
    with open(folder / name, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)


def test_check_flags_each_kind_of_leak(tmp_path):
    d = tmp_path / "bad"
    write(d, "auxen_funnel.csv", mte.FILES["auxen_funnel.csv"], [[1, "Lead", 4, 100.0], [2, "mail me at abc@example.com", 1, 25.0]])
    write(d, "retail_kpis.csv", mte.FILES["retail_kpis.csv"] + ["customer_key"], [["orders", "Orders", 1, 1, "2011-12-09", 12345]])
    write(d, "retail_country_revenue.csv", mte.FILES["retail_country_revenue.csv"], [["Call 9876543210", 1, 1, 1, 1.0], ["EAAGabcdefghijklmnopqrstuvwxyz1234", 1, 1, 1, 1.0]])
    write(d, "auxen_revenue_by_service.csv", mte.FILES["auxen_revenue_by_service.csv"], [["web", 2, 50000, 100.0, False, False]])
    write(d, "auxen_monthly_trend.csv", mte.FILES["auxen_monthly_trend.csv"], [["2026-01-01", 4, 1, 2, 1, 3, 66.7, 65000, False, False]])
    write(d, "secret_dump.csv", ["a"], [[1]])
    problems = " | ".join(mte.check_extracts(d))
    for fragment in ["looks like a email", "forbidden column", "looks like a phone", "looks like a token", "fewer than 3 projects",
                     "fewer than 3 won deals", "not a known extract file", "columns"]:
        assert fragment in problems


def test_check_flags_too_many_rows_and_an_empty_folder(tmp_path):
    d = tmp_path / "big"
    write(d, "retail_country_revenue.csv", mte.FILES["retail_country_revenue.csv"], [[f"C{i}", 1, 1, 1, 0.1] for i in range(mte.MAX_ROWS + 1)])
    assert any("too many" in p for p in mte.check_extracts(d))
    assert "no CSV files" in mte.check_extracts(tmp_path / "empty")[0]


def test_a_clean_folder_passes(tmp_path):
    d = tmp_path / "ok"
    write(d, "auxen_funnel.csv", mte.FILES["auxen_funnel.csv"], [[1, "Lead", 4, 100.0]])
    write(d, "auxen_revenue_by_service.csv", mte.FILES["auxen_revenue_by_service.csv"], [["Other (small groups)", 4, 80000, 100.0, False, False]])
    assert mte.check_extracts(d) == []
    assert mte.MIN_GROUP == 3
