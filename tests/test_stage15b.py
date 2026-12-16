"""Stage 15b tests: the clean-leads CSV export, the extra PivotTable columns and the Power Query script in the guide.
All data is SYNTHETIC; expected numbers are worked out by hand."""
import csv
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from openpyxl import load_workbook

from auxen_growth.config import ROOT
from auxen_growth.excel import build_workbook as bw
from auxen_growth.excel import export_clean_leads as ex
from test_stage6 import build, write_auxen
from test_stage15a import SOFFICE, recalculated

pytestmark = pytest.mark.usefixtures("clean_db")

GUIDE = (ROOT / "excel" / "BUILD_GUIDE.md").read_text(encoding="utf-8")


@pytest.fixture
def folder(tmp_path):
    write_auxen(tmp_path)
    build()
    return tmp_path


def read_export(tmp_path):
    path = tmp_path / "clean.csv"
    n = ex.export_clean_leads(path)
    with open(path, encoding="utf-8", newline="") as f:
        return n, list(csv.DictReader(f))


def test_export_has_one_tidy_row_per_lead(folder):
    n, rows = read_export(folder)
    assert n == 4 and list(rows[0]) == ex.COLUMNS
    by_id = {r["lead_id"]: r for r in rows}
    won = by_id["TL-0002"]
    assert (won["source"], won["channel_group"], won["service_interest"], won["qualified"], won["outcome"]) == (
        "whatsapp", "direct_message", "graphic_design", "1", "won")
    assert (won["created_date"], won["outcome_date"], won["days_to_close"], won["won"], won["is_decided"]) == (
        "2026-01-10", "2026-02-01", "22", "1", "1")
    assert won["cohort_revenue_inr"] == "25000.00" or float(won["cohort_revenue_inr"]) == 25000
    assert by_id["TL-0001"]["client_type"] == "unknown" and by_id["TL-0001"]["won"] == "0" and by_id["TL-0001"]["days_to_close"] == ""
    assert sum(int(r["won"]) for r in rows) == 2 and sum(int(r["is_decided"]) for r in rows) == 3


def test_export_needs_the_marts(tmp_path):
    from sqlalchemy import text
    from auxen_growth.db import get_engine
    with get_engine().begin() as conn:
        conn.execute(text("DROP SCHEMA IF EXISTS mart CASCADE; CREATE SCHEMA mart"))
    with pytest.raises(ex.ExportError, match="build-marts"):
        ex.export_clean_leads(tmp_path / "x.csv")
    # put the warehouse back for the tests that follow
    from auxen_growth.pipeline import main
    assert main(["init-db"]) == 0


def test_power_query_script_uses_only_columns_the_export_has():
    scripts = re.findall(r"```m\n(.*?)```", GUIDE, re.S)
    assert len(scripts) == 2
    used = set(re.findall(r'\{"([a-z_]+)"', scripts[0])) | set(re.findall(r"\[([a-z_]+)\]", scripts[1]))
    allowed = set(ex.COLUMNS) | {"month"}
    assert used <= allowed, f"not in the CSV: {sorted(used - allowed)}"
    assert "Columns = 13" in scripts[0] and len(ex.COLUMNS) == 13
    assert "Table.Distinct" in scripts[0] and "Text.Trim" in scripts[0] and "Table.Group" in scripts[1]


def test_cleaned_leads_has_the_pivot_helper_columns(folder):
    wb = load_workbook(bw.build_workbook(folder / "wb.xlsx", folder, sql_values={}, sql_note="test"))
    ws = wb["Cleaned_Leads"]
    headers = [c.value for c in ws[1]]
    assert headers[-3:] == ["lead", "won", "client_type"] and ws.tables["tblLeads"].ref == "A1:V5"


@pytest.mark.skipif(SOFFICE is None, reason="LibreOffice is not installed")
def test_pivot_helper_columns_calculate(folder):
    wb = load_workbook(recalculated(bw.build_workbook(folder / "wb.xlsx", folder, sql_values={}, sql_note="test")), data_only=True)
    ws = wb["Cleaned_Leads"]
    lead, won, ctype = ([ws.cell(row=r, column=c).value for r in range(2, 6)] for c in (20, 21, 22))
    assert (lead, won, ctype) == ([1, 1, 1, 1], [0, 1, 0, 1], ["unknown"] * 4)
