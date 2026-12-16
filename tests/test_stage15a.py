"""Stage 15a tests: the Excel workbook the builder makes. All data is SYNTHETIC; the Excel numbers are recalculated by
LibreOffice (when it is installed) and compared with the SQL snapshot, so Excel and SQL are checked against each other."""
import shutil
import subprocess
from pathlib import Path

import pytest
from openpyxl import load_workbook

from auxen_growth.excel import build_workbook as bw
from auxen_growth.ingest.auxen_files import ingest_all
from auxen_growth.report import snapshot
from test_stage6 import build, write_auxen

pytestmark = pytest.mark.usefixtures("clean_db")

SOFFICE = shutil.which("soffice") or shutil.which("libreoffice")


@pytest.fixture
def folder(tmp_path):
    write_auxen(tmp_path)                       # writes the four CSV files and loads them into the test database
    return tmp_path


def make(folder, sql_values=None, note="test"):
    return bw.build_workbook(folder / "wb.xlsx", folder, sql_values=sql_values or {}, sql_note=note)


def test_sheet_list_and_owner_sheets_are_marked_not_built(folder):
    wb = load_workbook(make(folder))
    assert wb.sheetnames == ["README_Lineage", "Raw_Leads", "Raw_Projects", "Raw_Costs", "Lookup_Map", "Cleaned_Leads",
                             "Cleaned_Projects", "Lead_Source_Analysis", "Revenue_Analysis", "Financial_Analysis",
                             "Pivot_Reports", "MIS_Monthly", "Dashboard", "Reconciliation"]
    for name in ("Pivot_Reports", "MIS_Monthly"):
        assert "NOT BUILT YET" in wb[name]["A3"].value
        assert not wb[name]._pivots and not wb[name]._charts
    dash = wb["Dashboard"]                                      # KPI cards are formulas; the owner adds charts, slicers and the action text
    assert dash["A5"].value == "Leads" and "Reconciliation!C6" in dash["A6"].value and "(not written yet)" in dash["A41"].value
    assert not dash._pivots and not dash._charts


def test_raw_sheets_hold_the_csv_exactly(folder):
    wb = load_workbook(make(folder))
    ws = wb["Raw_Leads"]
    assert [c.value for c in ws[1]] == bw.LEADS.column_names
    assert ws["A2"].value == "TL-0001" and ws["C2"].value == "2026-01-10"          # dates stay text, as in a CSV
    assert ws.max_row == 5                                                          # 4 leads
    costs = wb["Raw_Costs"]
    assert costs["A2"].value == "TP-0001" and costs["C2"].value == 1000 and costs["B3"].value is None   # blank stays blank


def test_required_excel_features_are_present(folder):
    wb = load_workbook(make(folder))
    cl = wb["Cleaned_Leads"]
    formulas = " ".join(str(c.value) for row in cl.iter_rows(min_row=2, max_row=2) for c in row)
    for token in ("TRIM(", "LOWER(", "DATEVALUE(", "IFERROR(", "_xlfn.XLOOKUP(", "INDEX(", "MATCH(", "COUNTIF(", "IF(", "TEXT("):
        assert token in formulas, token
    assert "tblLeads" in cl.tables
    analysis = " ".join(str(c.value) for row in wb["Lead_Source_Analysis"].iter_rows() for c in row if c.value)
    assert "COUNTIFS(" in analysis and "SUMIFS(" in analysis
    assert wb["Lead_Source_Analysis"].conditional_formatting and wb["Reconciliation"].conditional_formatting
    assert len(wb["Lookup_Map"].data_validations.dataValidation) == 3
    assert {"HourlyRate", "MinN", "LowWinRate", "ReconTolerance"} <= set(wb.defined_names)


def test_reconciliation_keeps_sql_values_separate_from_excel_formulas(folder):
    wb = load_workbook(make(folder, {"leads": 4, "win_rate_pct": 50.0}))
    rec = wb["Reconciliation"]
    rows = {r[0].value: r for r in rec.iter_rows(min_row=6, max_row=15)}
    assert rows["leads"][1].value == 4 and str(rows["leads"][2].value).startswith("=COUNTA(")
    assert rows["booked_revenue_inr"][1].value is None                       # no SQL value was given
    assert [r[0].value for r in rec.iter_rows(min_row=6, max_row=15)] == list(bw.RECON_KPIS)


def recalculated(path: Path) -> Path:
    out = path.parent / "recalc"
    out.mkdir()
    subprocess.run([SOFFICE, "--headless", "--convert-to", "xlsx", "--outdir", str(out), str(path)],
                   check=True, capture_output=True, timeout=180)
    return out / path.name


@pytest.mark.skipif(SOFFICE is None, reason="LibreOffice is not installed")
def test_excel_formulas_calculate_and_match_the_sql_snapshot(folder):  # T-21 (no #NAME? / #REF!) and the idea of R-08
    build()
    snapshot.write_snapshot(40)
    values, note = bw.sql_snapshot_values()
    assert values and "run 40" in note
    wb = load_workbook(recalculated(make(folder, values, note)), data_only=True)
    # no formula error anywhere, except the XLOOKUP column on a LibreOffice too old to know XLOOKUP
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for c in row:
                if isinstance(c.value, str) and c.value.startswith("#"):
                    assert ws.title == "Cleaned_Leads" and c.column_letter in ("H", "J"), (ws.title, c.coordinate, c.value)
    cl = wb["Cleaned_Leads"]
    assert [cl.cell(row=r, column=9).value for r in range(2, 6)] == ["referral", "direct_message", "outbound", "direct_message"]   # INDEX/MATCH twin
    rec = {r[0].value: (r[1].value, r[2].value, r[4].value) for r in wb["Reconciliation"].iter_rows(min_row=6, max_row=15)}
    assert all(status == "OK" for _, _, status in rec.values()), rec
    assert rec["decided_win_rate_pct"][1] == pytest.approx(66.7) and rec["median_days_to_close"][1] == pytest.approx(36.0)
    assert rec["gross_margin_pct"][1] == pytest.approx(94.0) and rec["booked_revenue_inr"][1] == 80000


@pytest.mark.skipif(SOFFICE is None, reason="LibreOffice is not installed")
def test_lead_source_and_financial_sheets_recalculate_to_hand_values(folder):
    wb = load_workbook(recalculated(make(folder)), data_only=True)
    src = {r[0].value: [c.value for c in r] for r in wb["Lead_Source_Analysis"].iter_rows(min_row=5, max_row=15)}
    assert src["whatsapp"][1:5] == [1, 1, 1, 0] and src["cold_outreach"][1:5] == [1, 0, 0, 1]
    assert src["All sources"][1:5] == [4, 1, 2, 1] and src["All sources"][7] == pytest.approx(66.7)
    assert src["whatsapp"][11] == "no (n<10)"                                # small-n gate shows
    fin = {r[0].value: [c.value for c in r] for r in wb["Financial_Analysis"].iter_rows(min_row=5, max_row=12)}
    assert fin["All services"][2] == 1 and fin["All services"][5] == 1500 and fin["All services"][7] == pytest.approx(94.0)


def test_a_kpi_that_sql_reports_as_empty_is_na_not_missing(folder):
    wb = load_workbook(make(folder, {"leads": 4, "gross_margin_pct": None}))
    rec = {r[0].value: r for r in wb["Reconciliation"].iter_rows(min_row=6, max_row=15)}
    assert rec["gross_margin_pct"][1].value == "n/a" and "OK (no data in either)" in rec["gross_margin_pct"][4].value
    assert rec["booked_revenue_inr"][1].value is None and '"SQL value missing"' in rec["booked_revenue_inr"][4].value


@pytest.mark.skipif(SOFFICE is None, reason="LibreOffice is not installed")
def test_dashboard_cards_and_na_status_calculate(folder):
    build()
    snapshot.write_snapshot(41)
    values, note = bw.sql_snapshot_values()
    wb = load_workbook(recalculated(make(folder, values, note)), data_only=True)
    dash = wb["Dashboard"]
    cards = {dash.cell(row=5, column=c).value: (dash.cell(row=6, column=c).value, dash.cell(row=7, column=c).value) for c in range(1, 12, 2)}
    assert cards["Leads"] == (4, "n = 4 leads") and cards["Decided win rate %"][0] == pytest.approx(66.7)
    assert cards["Decided win rate %"][1] == "n = 3 decided leads" and cards["Avg deal value (INR)"] == (32500, "n = 2 won leads")
    assert cards["Median days to close"][0] == pytest.approx(36.0)
    status = {r[0].value: r[4].value for r in wb["Reconciliation"].iter_rows(min_row=6, max_row=15)}
    assert status["gross_margin_pct"] == "OK" or status["gross_margin_pct"].startswith("OK")
