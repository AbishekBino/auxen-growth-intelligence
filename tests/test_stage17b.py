"""Stage 17b tests: the Tableau build guide covers every extract file and states the privacy rules. No database needed."""
from auxen_growth.config import ROOT
from auxen_growth.report import make_tableau_extracts as mte

GUIDE = (ROOT / "dashboard" / "tableau" / "BUILD_GUIDE.md").read_text(encoding="utf-8")


def test_guide_names_the_extract_files_it_uses():
    for name in ("auxen_kpis.csv", "auxen_funnel.csv", "auxen_monthly_trend.csv", "auxen_revenue_by_service.csv",
                 "retail_kpis.csv", "retail_monthly_revenue.csv", "retail_country_revenue.csv"):
        assert name in mte.FILES and name in GUIDE


def test_guide_states_the_privacy_rule_and_the_attribution():
    assert f"fewer than {mte.MIN_GROUP}" in GUIDE and mte.OTHER in GUIDE
    assert "CC BY 4.0" in GUIDE and "Daqing Chen" in GUIDE
    assert "private/incognito" in GUIDE


def test_guide_does_not_ask_to_connect_tableau_to_row_level_data():
    assert "Never connect Tableau to the database" in GUIDE
    assert "significant" in GUIDE.split("## 8")[1]                     # only in the "not OK" list
