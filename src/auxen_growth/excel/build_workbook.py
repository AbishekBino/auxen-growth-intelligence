"""Builds excel/Auxen_Analytics_Workbook.xlsx: the sheets the BUILDER makes (Stage 15a).

    python -m auxen_growth.excel.build_workbook

The workbook is an INDEPENDENT analysis: the Raw sheets hold the CSV files exactly as they are, and every other number is an
Excel formula on top of them (TRIM, LOWER, DATEVALUE, IFERROR, XLOOKUP with an INDEX/MATCH twin, COUNTIFS, SUMIFS, nested IF).
It never copies SQL results into the analysis sheets. Only the Reconciliation sheet holds SQL numbers, next to the Excel ones.
The owner-built sheets (Pivot_Reports, MIS_Monthly, Dashboard) are created as clearly marked "not built yet" pages; see excel/BUILD_GUIDE.md.
Formulas have no stored results until the file is opened and saved once in Excel.
"""
import csv
import logging
from datetime import date, datetime
from pathlib import Path

import yaml
from openpyxl import Workbook
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.formula import ArrayFormula
from openpyxl.worksheet.table import Table, TableStyleInfo

from ..config import ROOT, get_settings
from ..gates import load_gates
from ..ingest.auxen_files import AUXEN_DIR
from ..ingest.contracts import COSTS, LEADS, OUTCOMES, PAYMENT_STATUSES, PROJECTS, SERVICES, SOURCES

log = logging.getLogger("auxen_growth")

OUT_PATH = ROOT / "excel" / "Auxen_Analytics_Workbook.xlsx"
HEADER_FILL = PatternFill("solid", fgColor="1F3A5F")
HEADER_FONT = Font(bold=True, color="FFFFFF")
NOTE_FONT = Font(italic=True, color="666666")
RED = PatternFill("solid", bgColor="F8CBAD", fgColor="F8CBAD")
AMBER = PatternFill("solid", bgColor="FFE699", fgColor="FFE699")
DATE_FORMAT = "yyyy-mm-dd"

# Reconciliation: (snapshot kpi name, label, tolerance note). The Excel formula for each is built in _reconciliation().
RECON_KPIS = ("leads", "qualified_rate_pct", "win_rate_pct", "decided_win_rate_pct", "cohort_revenue_inr", "booked_revenue_inr",
              "avg_deal_value_inr", "revenue_per_lead_inr", "median_days_to_close", "gross_margin_pct")


def read_csv_rows(path: Path, contract) -> list[list]:
    """The file's rows exactly as written. Numbers become numbers, everything else (dates, flags, text) stays text, like a CSV opened in Excel."""
    if not path.exists():
        return []
    number_cols = {i for i, c in enumerate(contract.columns) if c.type in ("number", "integer")}
    with open(path, encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        next(reader, None)
        out = []
        for raw in reader:
            if not any(cell.strip() for cell in raw):
                continue
            row = []
            for i in range(len(contract.columns)):
                cell = raw[i] if i < len(raw) else ""
                if cell == "":
                    row.append(None)
                elif i in number_cols:
                    try:
                        num = float(cell)
                        row.append(int(num) if num.is_integer() else num)
                    except ValueError:
                        row.append(cell)            # keep the mess as it is; the cleaning formulas deal with it
                else:
                    row.append(cell)
            out.append(row)
    return out


def _header(ws, row: int, names) -> None:
    for c, name in enumerate(names, 1):
        cell = ws.cell(row=row, column=c, value=name)
        cell.fill, cell.font = HEADER_FILL, HEADER_FONT
        cell.alignment = Alignment(wrap_text=True, vertical="center")


def _widths(ws, widths: dict) -> None:
    for col, w in widths.items():
        ws.column_dimensions[col].width = w


def _as_of(leads: list[list], projects: list[list]) -> date | None:
    days = []
    for rows, cols in ((leads, (2, 15)), (projects, (4,))):
        for r in rows:
            for c in cols:
                if r[c]:
                    try:
                        days.append(datetime.strptime(str(r[c]).strip()[:10], "%Y-%m-%d").date())
                    except ValueError:
                        pass
    return max(days) if days else None


def _lookup(ws, rate: float, gates: dict) -> None:
    channels = yaml.safe_load((ROOT / "config" / "channels.yaml").read_text(encoding="utf-8"))
    services = yaml.safe_load((ROOT / "config" / "services.yaml").read_text(encoding="utf-8"))
    _header(ws, 1, ["source", "channel_group"])
    for i, s in enumerate(SOURCES, 2):
        ws.cell(row=i, column=1, value=s)
        ws.cell(row=i, column=2, value=channels.get(s, "other"))
    _header(ws, 1, ["source", "channel_group"])
    ws.cell(row=1, column=4, value="service")
    ws.cell(row=1, column=5, value="service_family")
    for c in (4, 5):
        ws.cell(row=1, column=c).fill, ws.cell(row=1, column=c).font = HEADER_FILL, HEADER_FONT
    for i, s in enumerate(SERVICES, 2):
        ws.cell(row=i, column=4, value=s)
        ws.cell(row=i, column=5, value=services.get(s, "other"))
    for c, (name, values) in enumerate((("outcome", OUTCOMES), ("payment_status", PAYMENT_STATUSES)), 7):
        ws.cell(row=1, column=c, value=name).fill = HEADER_FILL
        ws.cell(row=1, column=c).font = HEADER_FONT
        for i, v in enumerate(values, 2):
            ws.cell(row=i, column=c, value=v)
    for c, name in ((10, "parameter"), (11, "value"), (12, "note")):
        ws.cell(row=1, column=c, value=name).fill = HEADER_FILL
        ws.cell(row=1, column=c).font = HEADER_FONT
    params = [("HourlyRate", rate, "Internal hourly rate in INR (assumption D8). Used for the acquisition cost proxy."),
              ("MinN", gates["comparison_min_n"], "Small-n gate (config/gates.yaml): fewer leads than this = not enough data to compare."),
              ("LowWinRate", 10, "Decided win rate (percent) below this is highlighted red when there is enough data."),
              ("ReconTolerance", 0.05, "Largest difference between SQL and Excel that still counts as OK (rounding).")]
    for i, (name, value, note) in enumerate(params, 2):
        ws.cell(row=i, column=10, value=name)
        ws.cell(row=i, column=11, value=value).fill = PatternFill("solid", fgColor="FFF2CC")
        ws.cell(row=i, column=12, value=note)
        ws.parent.defined_names[name] = DefinedName(name, attr_text=f"Lookup_Map!$K${i}")
    rate_check = DataValidation(type="decimal", operator="greaterThanOrEqual", formula1="0", showErrorMessage=True,
                                errorTitle="Not allowed", error="Enter a number that is 0 or more.")
    n_check = DataValidation(type="whole", operator="greaterThanOrEqual", formula1="1", showErrorMessage=True,
                             errorTitle="Not allowed", error="Enter a whole number, 1 or more.")
    pct_check = DataValidation(type="decimal", operator="between", formula1="0", formula2="100", showErrorMessage=True,
                               errorTitle="Not allowed", error="Enter a percent between 0 and 100.")
    for dv in (rate_check, n_check, pct_check):
        ws.add_data_validation(dv)
    rate_check.add("K2"); rate_check.add("K5"); n_check.add("K3"); pct_check.add("K4")
    _widths(ws, {"A": 24, "B": 18, "D": 18, "E": 16, "G": 10, "H": 16, "J": 16, "K": 10, "L": 70})


def _cleaned_projects(ws, n: int, n_costs: int) -> None:
    cols = ["project_id", "lead_id", "service_cleaned", "service", "start_date", "month", "revenue_inr", "actual_hours",
            "costs_recorded", "direct_cost_inr", "gross_profit_inr"]
    _header(ws, 1, cols)
    cost_last = max(n_costs + 1, 2)
    for r in range(2, n + 2):
        ws.cell(row=r, column=1, value=f"=TRIM(Raw_Projects!A{r})")
        ws.cell(row=r, column=2, value=f"=TRIM(Raw_Projects!B{r})")
        ws.cell(row=r, column=3, value=f'=LOWER(SUBSTITUTE(TRIM(Raw_Projects!D{r})," ","_"))')
        ws.cell(row=r, column=4, value=f'=IF(COUNTIF(Lookup_Map!$D$2:$D$8,C{r})>0,C{r},"other")')
        ws.cell(row=r, column=5, value=f'=IFERROR(DATEVALUE(TRIM(Raw_Projects!E{r})),"")').number_format = DATE_FORMAT
        ws.cell(row=r, column=6, value=f'=IF(E{r}="","",TEXT(E{r},"yyyy-mm"))')
        ws.cell(row=r, column=7, value=f"=IFERROR(VALUE(Raw_Projects!G{r}),0)")
        ws.cell(row=r, column=8, value=f"=IFERROR(VALUE(Raw_Projects!J{r}),0)")
        ws.cell(row=r, column=9, value=(f"=IF(ISNUMBER(MATCH(A{r},Raw_Costs!$A$2:$A${cost_last},0)),"
                                                    f"IF(COUNTA(INDEX(Raw_Costs!$B$2:$F${cost_last},MATCH(A{r},Raw_Costs!$A$2:$A${cost_last},0),0))>0,1,0),0)"))
        ws.cell(row=r, column=10, value=f'=IF(I{r}=1,SUM(INDEX(Raw_Costs!$B$2:$F${cost_last},MATCH(A{r},Raw_Costs!$A$2:$A${cost_last},0),0)),"")')
        ws.cell(row=r, column=11, value=f'=IF(I{r}=1,G{r}-J{r},"")')
    ws.freeze_panes = "A2"
    _widths(ws, {c: 16 for c in "ABCDEFGHIJK"})


def _cleaned_leads(ws, n: int, n_projects: int) -> None:
    cols = ["lead_id", "created_date", "source", "service", "qualified", "outcome", "outcome_date",
            "channel_group_xlookup", "channel_group", "lookup_check", "month", "days_to_close", "stage", "is_decided",
            "duplicate_flag", "effort_hours", "ad_spend_inr", "cost_proxy_inr", "cohort_revenue_inr", "lead", "won", "client_type"]
    _header(ws, 1, cols)
    last, plast = n + 1, max(n_projects + 1, 2)
    for r in range(2, n + 2):
        f = {
            1: f"=TRIM(Raw_Leads!A{r})",
            2: f'=IFERROR(DATEVALUE(TRIM(Raw_Leads!C{r})),"")',
            3: f"=LOWER(TRIM(Raw_Leads!D{r}))",
            4: f"=LOWER(TRIM(Raw_Leads!H{r}))",
            5: f'=IF(LOWER(TRIM(Raw_Leads!L{r}))="true",1,0)',
            6: f"=LOWER(TRIM(Raw_Leads!P{r}))",
            7: f'=IFERROR(DATEVALUE(TRIM(Raw_Leads!Q{r})),"")',
            8: f'=_xlfn.XLOOKUP(C{r},Lookup_Map!$A$2:$A$11,Lookup_Map!$B$2:$B$11,"unmapped")',
            9: f'=IFERROR(INDEX(Lookup_Map!$B$2:$B$11,MATCH(C{r},Lookup_Map!$A$2:$A$11,0)),"unmapped")',
            10: f'=IF(H{r}=I{r},"ok","DIFF")',
            11: f'=IF(B{r}="","",TEXT(B{r},"yyyy-mm"))',
            12: f'=IF(AND(F{r}="won",ISNUMBER(B{r}),ISNUMBER(G{r})),G{r}-B{r},"")',
            13: f'=IF(F{r}="won","Won",IF(F{r}="lost","Lost",IF(E{r}=1,"Qualified","New")))',
            14: f'=IF(OR(F{r}="won",F{r}="lost"),1,0)',
            15: f'=IF(COUNTIF($A$2:$A${last},A{r})>1,"DUPLICATE","")',
            16: f"=IFERROR(VALUE(Raw_Leads!S{r}),0)",
            17: f"=IFERROR(VALUE(Raw_Leads!T{r}),0)",
            18: f"=P{r}*HourlyRate+Q{r}",
            19: f"=SUMIFS(Cleaned_Projects!$G$2:$G${plast},Cleaned_Projects!$B$2:$B${plast},A{r})",
            20: "=1",                                                    # lead: lets a PivotTable calculated field divide by leads
            21: f'=IF(F{r}="won",1,0)',                                  # won: 1 or 0, so Sum of won = number of won leads
            22: f'=IF(TRIM(Raw_Leads!I{r})="","unknown",LOWER(TRIM(Raw_Leads!I{r})))',
        }
        for c, formula in f.items():
            ws.cell(row=r, column=c, value=formula)
        ws.cell(row=r, column=2).number_format = DATE_FORMAT
        ws.cell(row=r, column=7).number_format = DATE_FORMAT
    if n:
        table = Table(displayName="tblLeads", ref=f"A1:V{last}")
        table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
        ws.add_table(table)
    ws.freeze_panes = "B2"
    _widths(ws, {get_column_letter(c): 15 for c in range(1, 23)})
    ws.column_dimensions["H"].width = 22


def _lead_source_analysis(ws, n: int) -> None:
    last = max(n + 1, 2)
    rng = lambda col: f"Cleaned_Leads!${col}$2:${col}${last}"
    ws["A1"] = "Lead source analysis (formulas on Cleaned_Leads)"; ws["A1"].font = Font(bold=True, size=13)
    ws["A2"] = "Rates are percent with one decimal. 'Enough data?' uses the MinN gate on the Lookup_Map sheet."; ws["A2"].font = NOTE_FONT
    names = ["source", "leads", "qualified", "won", "lost", "qualified_rate_pct", "win_rate_pct", "decided_win_rate_pct",
             "cohort_revenue_inr", "cost_proxy_inr", "cost_per_won_inr", "enough_data"]
    _header(ws, 4, names)
    first = 5
    for i, _ in enumerate(SOURCES):
        r = first + i
        ws.cell(row=r, column=1, value=f"=Lookup_Map!A{2 + i}")
        ws.cell(row=r, column=2, value=f"=COUNTIFS({rng('C')},$A{r})")
        ws.cell(row=r, column=3, value=f"=COUNTIFS({rng('C')},$A{r},{rng('E')},1)")
        ws.cell(row=r, column=4, value=f'=COUNTIFS({rng("C")},$A{r},{rng("F")},"won")')
        ws.cell(row=r, column=5, value=f'=COUNTIFS({rng("C")},$A{r},{rng("F")},"lost")')
        ws.cell(row=r, column=9, value=f"=SUMIFS({rng('S')},{rng('C')},$A{r})")
        ws.cell(row=r, column=10, value=f"=SUMIFS({rng('R')},{rng('C')},$A{r})")
    total = first + len(SOURCES)
    ws.cell(row=total, column=1, value="All sources").font = Font(bold=True)
    for c in (2, 3, 4, 5, 9, 10):
        col = get_column_letter(c)
        ws.cell(row=total, column=c, value=f"=SUM({col}{first}:{col}{total - 1})").font = Font(bold=True)
    for r in range(first, total + 1):
        ws.cell(row=r, column=6, value=f'=IFERROR(ROUND(100*C{r}/B{r},1),"")')
        ws.cell(row=r, column=7, value=f'=IFERROR(ROUND(100*D{r}/B{r},1),"")')
        ws.cell(row=r, column=8, value=f'=IFERROR(ROUND(100*D{r}/(D{r}+E{r}),1),"")')
        ws.cell(row=r, column=11, value=f'=IFERROR(ROUND(J{r}/D{r},2),"")')
        ws.cell(row=r, column=12, value=f'=IF(B{r}>=MinN,"yes","no (n<"&MinN&")")')
    ws.conditional_formatting.add(f"H{first}:H{total - 1}", FormulaRule(
        formula=[f'AND(L{first}="yes",ISNUMBER(H{first}),H{first}<LowWinRate)'], fill=RED))
    ws.conditional_formatting.add(f"K{first}:K{total - 1}", FormulaRule(
        formula=[f'AND(L{first}="yes",ISNUMBER(K{first}),ISNUMBER($K${total}),K{first}>$K${total})'], fill=AMBER))
    ws["A18"] = "Red: decided win rate below LowWinRate (only where there is enough data). Amber: cost per won deal above the all-sources figure."
    ws["A18"].font = NOTE_FONT
    ws.freeze_panes = "B5"
    _widths(ws, {"A": 24, **{get_column_letter(c): 14 for c in range(2, 13)}})


def _months(projects: list[list]) -> list[str]:
    found = set()
    for r in projects:
        try:
            found.add(datetime.strptime(str(r[4]).strip()[:10], "%Y-%m-%d").strftime("%Y-%m"))
        except (ValueError, TypeError):
            pass
    return sorted(found)


def _revenue_analysis(ws, n_projects: int, months: list[str]) -> None:
    last = max(n_projects + 1, 2)
    rng = lambda col: f"Cleaned_Projects!${col}$2:${col}${last}"
    ws["A1"] = "Revenue analysis (formulas on Cleaned_Projects)"; ws["A1"].font = Font(bold=True, size=13)
    _header(ws, 3, ["service", "projects", "revenue_inr", "actual_hours (projects with hours)", "effective_hourly_rate_inr"])
    first = 4
    for i, _ in enumerate(SERVICES):
        r = first + i
        ws.cell(row=r, column=1, value=f"=Lookup_Map!D{2 + i}")
        ws.cell(row=r, column=2, value=f"=COUNTIFS({rng('D')},$A{r})")
        ws.cell(row=r, column=3, value=f"=SUMIFS({rng('G')},{rng('D')},$A{r})")
        ws.cell(row=r, column=4, value=f'=SUMIFS({rng("H")},{rng("D")},$A{r},{rng("H")},">0")')
        ws.cell(row=r, column=5, value=f'=IFERROR(ROUND(SUMIFS({rng("G")},{rng("D")},$A{r},{rng("H")},">0")/D{r},2),"")')
    total = first + len(SERVICES)
    ws.cell(row=total, column=1, value="All services").font = Font(bold=True)
    for c in (2, 3, 4):
        col = get_column_letter(c)
        ws.cell(row=total, column=c, value=f"=SUM({col}{first}:{col}{total - 1})").font = Font(bold=True)
    ws.cell(row=total, column=5, value=f'=IFERROR(ROUND(SUMIFS({rng("G")},{rng("H")},">0")/D{total},2),"")')
    start = total + 3
    ws.cell(row=start - 1, column=1, value="Booked revenue by month (grouped by project start date)").font = Font(bold=True)
    _header(ws, start, ["month", "projects", "booked_revenue_inr"])
    for i, m in enumerate(months, start + 1):
        ws.cell(row=i, column=1, value=m)
        ws.cell(row=i, column=2, value=f"=COUNTIFS({rng('F')},$A{i})")
        ws.cell(row=i, column=3, value=f"=SUMIFS({rng('G')},{rng('F')},$A{i})")
    end = start + len(months) + 1
    ws.cell(row=end, column=1, value="All months").font = Font(bold=True)
    ws.cell(row=end, column=3, value=f"=SUM(C{start + 1}:C{end - 1})" if months else 0).font = Font(bold=True)
    _widths(ws, {"A": 24, "B": 12, "C": 16, "D": 22, "E": 24})


def _financial_analysis(ws, n_projects: int) -> None:
    last = max(n_projects + 1, 2)
    rng = lambda col: f"Cleaned_Projects!${col}$2:${col}${last}"
    ws["A1"] = "Financial analysis by service (only projects with recorded costs count towards margin and ROI)"; ws["A1"].font = Font(bold=True, size=13)
    ws["A2"] = "A project with no cost row has UNKNOWN costs, not zero costs, so it is left out of profit, margin and ROI."; ws["A2"].font = NOTE_FONT
    _header(ws, 4, ["service", "projects", "projects_with_costs", "revenue_inr (all)", "revenue_inr (with costs)", "direct_cost_inr",
                    "gross_profit_inr", "gross_margin_pct", "roi_pct"])
    first = 5
    for i, _ in enumerate(SERVICES):
        r = first + i
        ws.cell(row=r, column=1, value=f"=Lookup_Map!D{2 + i}")
        ws.cell(row=r, column=2, value=f"=COUNTIFS({rng('D')},$A{r})")
        ws.cell(row=r, column=3, value=f"=COUNTIFS({rng('D')},$A{r},{rng('I')},1)")
        ws.cell(row=r, column=4, value=f"=SUMIFS({rng('G')},{rng('D')},$A{r})")
        ws.cell(row=r, column=5, value=f"=SUMIFS({rng('G')},{rng('D')},$A{r},{rng('I')},1)")
        ws.cell(row=r, column=6, value=f"=SUMIFS({rng('J')},{rng('D')},$A{r})")
        ws.cell(row=r, column=7, value=f"=SUMIFS({rng('K')},{rng('D')},$A{r})")
    total = first + len(SERVICES)
    ws.cell(row=total, column=1, value="All services").font = Font(bold=True)
    for c in range(2, 8):
        col = get_column_letter(c)
        ws.cell(row=total, column=c, value=f"=SUM({col}{first}:{col}{total - 1})").font = Font(bold=True)
    for r in range(first, total + 1):
        ws.cell(row=r, column=8, value=f'=IFERROR(ROUND(100*G{r}/E{r},1),"")')
        ws.cell(row=r, column=9, value=f'=IFERROR(ROUND(100*G{r}/F{r},1),"")')
    _widths(ws, {"A": 24, **{get_column_letter(c): 16 for c in range(2, 10)}})


def _reconciliation(ws, n: int, n_projects: int, sql_values: dict | None, sql_note: str) -> None:
    ll, pl = max(n + 1, 2), max(n_projects + 1, 2)
    L = lambda col: f"Cleaned_Leads!${col}$2:${col}${ll}"
    P = lambda col: f"Cleaned_Projects!${col}$2:${col}${pl}"
    ws["A1"] = "Reconciliation: SQL against Excel"; ws["A1"].font = Font(bold=True, size=13)
    ws["A2"] = sql_note; ws["A2"].font = NOTE_FONT
    ws["A3"] = ("SQL values are written by build_workbook.py from mart.kpi_snapshot (latest run). Excel values are live formulas. "
                "Status uses ReconTolerance on Lookup_Map. Save the file once in Excel so reconcile.py can read the results.")
    ws["A3"].font = NOTE_FONT
    _header(ws, 5, ["kpi", "sql_value", "excel_value", "difference", "status"])
    excel = {
        "leads": f"=COUNTA({L('A')})",
        "qualified_rate_pct": f'=IFERROR(ROUND(100*SUM({L("E")})/COUNTA({L("A")}),1),"")',
        "win_rate_pct": f'=IFERROR(ROUND(100*COUNTIF({L("F")},"won")/COUNTA({L("A")}),1),"")',
        "decided_win_rate_pct": f'=IFERROR(ROUND(100*COUNTIF({L("F")},"won")/SUM({L("N")}),1),"")',
        "cohort_revenue_inr": f"=SUM({L('S')})",
        "booked_revenue_inr": f"=SUM({P('G')})",
        "avg_deal_value_inr": f'=IFERROR(ROUND(SUMIFS({L("S")},{L("F")},"won")/COUNTIF({L("F")},"won"),2),"")',
        "revenue_per_lead_inr": f'=IFERROR(ROUND(SUM({L("S")})/COUNTA({L("A")}),2),"")',
        "gross_margin_pct": f'=IFERROR(ROUND(100*SUM({P("K")})/SUMIFS({P("G")},{P("I")},1),1),"")',
    }
    for i, kpi in enumerate(RECON_KPIS, 6):
        ws.cell(row=i, column=1, value=kpi)
        has_sql = sql_values is not None and kpi in sql_values
        sql = (sql_values or {}).get(kpi)
        ws.cell(row=i, column=2, value=("n/a" if has_sql and sql is None else None if sql is None else float(sql)))
        if kpi == "median_days_to_close":
            ws.cell(row=i, column=3).value = ArrayFormula(f"C{i}", f'=IFERROR(ROUND(MEDIAN(IF({L("F")}="won",IF(ISNUMBER({L("L")}),{L("L")}))),1),"")')
        else:
            ws.cell(row=i, column=3, value=excel[kpi])
        ws.cell(row=i, column=4, value=f'=IF(OR(B{i}="",B{i}="n/a",C{i}=""),"",ROUND(C{i}-B{i},2))')
        ws.cell(row=i, column=5, value=(f'=IF(B{i}="","SQL value missing",IF(B{i}="n/a",IF(C{i}="","OK (no data in either)","DIFF"),'
                                        f'IF(C{i}="","Excel value missing",IF(ABS(D{i})<=ReconTolerance,"OK","DIFF"))))'))
    end = 5 + len(RECON_KPIS)
    ws.conditional_formatting.add(f"E6:E{end}", FormulaRule(formula=['E6="DIFF"'], fill=RED))
    ws.conditional_formatting.add(f"E6:E{end}", FormulaRule(formula=['OR(E6="SQL value missing",E6="Excel value missing")'], fill=AMBER))
    _widths(ws, {"A": 28, "B": 16, "C": 16, "D": 14, "E": 20})


def _owner_sheet(ws, title: str, what: str) -> None:
    ws["A1"] = title; ws["A1"].font = Font(bold=True, size=14)
    ws["A3"] = "NOT BUILT YET: this sheet is built by the owner in Excel."; ws["A3"].font = Font(bold=True, color="C00000")
    ws["A4"] = what
    ws["A5"] = "Click-by-click steps: excel/BUILD_GUIDE.md"
    ws.column_dimensions["A"].width = 110


# (label, Reconciliation row, number format, how to show the n under the card)
CARDS = [("Leads", 6, "0", 'COUNT_LEADS'), ("Win rate %", 8, "0.0", 'COUNT_LEADS'), ("Decided win rate %", 9, "0.0", 'COUNT_DECIDED'),
         ("Cohort revenue (INR)", 10, "#,##0", 'COUNT_LEADS'), ("Avg deal value (INR)", 12, "#,##0", 'COUNT_WON'),
         ("Median days to close", 14, "0.0", 'COUNT_WON')]


def _dashboard(ws, n: int) -> None:
    """KPI cards are plain formulas that point at the Reconciliation sheet's Excel column. Charts, slicers and the
    recommended action are left for the owner."""
    ll = max(n + 1, 2)
    counts = {"COUNT_LEADS": f"COUNTA(Cleaned_Leads!$A$2:$A${ll})", "COUNT_DECIDED": f"SUM(Cleaned_Leads!$N$2:$N${ll})",
              "COUNT_WON": f"SUM(Cleaned_Leads!$U$2:$U${ll})"}
    labels = {"COUNT_LEADS": "leads", "COUNT_DECIDED": "decided leads", "COUNT_WON": "won leads"}
    ws["A1"] = "Auxen dashboard"; ws["A1"].font = Font(bold=True, size=16)
    ws["A2"] = "KPI cards below are formulas (already built). YOU add: charts, slicers and the recommended action. Steps: excel/BUILD_GUIDE.md, section 3."
    ws["A2"].font = Font(italic=True, color="C00000")
    ws["A3"] = "Small sample: read every number together with its n. No trends or 'significant' claims from this few rows."
    ws["A3"].font = NOTE_FONT
    card_fill = PatternFill("solid", fgColor="EAF1FB")
    for i, (label, rec_row, fmt, basis) in enumerate(CARDS):
        col = 1 + i * 2                                    # cards in columns A, C, E, G, I, K (each one column wide, spaced by a gap)
        L = get_column_letter(col)
        ws.cell(row=5, column=col, value=label).font = Font(bold=True, color="1F3A5F")
        value = ws.cell(row=6, column=col, value=f'=IF(Reconciliation!C{rec_row}="","n/a",Reconciliation!C{rec_row})')
        value.font, value.number_format, value.alignment = Font(bold=True, size=22), fmt, Alignment(horizontal="left")
        ws.cell(row=7, column=col, value=f'="n = "&{counts[basis]}&" {labels[basis]}"').font = NOTE_FONT
        for r in (5, 6, 7):
            ws.cell(row=r, column=col).fill = card_fill
        ws.column_dimensions[L].width = 24
        if col > 1:
            ws.column_dimensions[get_column_letter(col - 1)].width = 3
    ws["A9"] = "Gross margin and cost per won deal are not shown: there are no direct costs or acquisition hours in the data yet (shown as n/a on Reconciliation)."
    ws["A9"].font = NOTE_FONT
    ws["A11"] = "Charts and slicers go below this line (copy the pivot charts from Pivot_Reports)."
    ws["A11"].font = NOTE_FONT
    ws["A40"] = "Recommended action (write this last, after you have looked at the real numbers):"; ws["A40"].font = Font(bold=True)
    ws["A41"] = "(not written yet)"; ws["A41"].font = Font(italic=True, color="C00000")


def _readme(ws, as_of: date | None, counts: dict) -> None:
    rows = [
        ("Auxen Analytics Workbook", ""),
        ("Purpose", "An independent Excel analysis of Auxen's own lead and project data. It is checked against the SQL warehouse on the Reconciliation sheet."),
        ("Data as of", as_of.isoformat() if as_of else "no data loaded"),
        ("Rows loaded", f"{counts['leads']} leads, {counts['projects']} projects, {counts['costs']} cost rows (small sample: see the small-n gates)"),
        ("Public data", "None. This workbook holds Auxen's own data only (pseudonymised ids). Do not publish it."),
        ("", ""),
        ("Sheet", "What it holds (who builds it)"),
        ("Raw_Leads, Raw_Projects, Raw_Costs", "The CSV files exactly as they are, nothing cleaned (builder)"),
        ("Lookup_Map", "Source to channel group, service to family, lists, and the editable parameters (builder)"),
        ("Cleaned_Leads", "Excel Table tblLeads (22 columns incl. lead, won, client_type for PivotTables): formulas only. TRIM, LOWER, DATEVALUE, IFERROR, XLOOKUP plus INDEX/MATCH twin, COUNTIF duplicate flag, nested IF stage (builder)"),
        ("Cleaned_Projects", "Helper sheet (not in the blueprint list): the same cleaning for projects and costs, so the analysis sheets can use SUMIFS (builder)"),
        ("Lead_Source_Analysis", "COUNTIFS / SUMIFS by source, rates, conditional formatting (builder)"),
        ("Revenue_Analysis", "SUMIFS by service and by month, effective hourly rate (builder)"),
        ("Financial_Analysis", "Revenue, direct costs, gross profit, margin and ROI by service (builder)"),
        ("Pivot_Reports", "PivotTables with slicers and pivot charts (OWNER, not built yet)"),
        ("MIS_Monthly", "Monthly MIS table using Power Query (OWNER, not built yet)"),
        ("Dashboard", "KPI cards are formulas (builder). Charts, slicers and the recommended action are the OWNER's, not built yet"),
        ("Reconciliation", "SQL value, Excel value, difference, status (builder; save once in Excel before reconcile.py reads it)"),
        ("", ""),
        ("Rules", "Edit parameters only on Lookup_Map. Re-run build_workbook.py when the CSV data changes (formulas cover the rows that existed at build time)."),
        ("Duplicates", "A lead id that appears twice is flagged DUPLICATE on Cleaned_Leads. SQL keeps one row per id, so duplicates show up as a DIFF on Reconciliation."),
        ("XLOOKUP", "Needs Microsoft 365 or Excel 2021+. The INDEX/MATCH twin column gives the same answer in older Excel; lookup_check says ok or DIFF."),
    ]
    for r, (a, b) in enumerate(rows, 1):
        ws.cell(row=r, column=1, value=a).font = Font(bold=True, size=14 if r == 1 else 11)
        ws.cell(row=r, column=2, value=b).alignment = Alignment(wrap_text=True, vertical="top")
    _widths(ws, {"A": 34, "B": 120})


def sql_snapshot_values() -> tuple[dict | None, str]:
    """The latest Auxen snapshot from the database, or (None, why not)."""
    try:
        from sqlalchemy import text
        from .. import db
        with db.get_engine().connect() as conn:
            if conn.execute(text("SELECT to_regclass('mart.kpi_snapshot')")).scalar() is None:
                return None, "No SQL values yet: run 'python -m auxen_growth.pipeline snapshot' and rebuild this workbook."
            run = conn.execute(text("SELECT MAX(run_id) FROM mart.kpi_snapshot WHERE scope = 'auxen'")).scalar()
            if run is None:
                return None, "No SQL values yet: run 'python -m auxen_growth.pipeline snapshot' and rebuild this workbook."
            rows = conn.execute(text("SELECT kpi, value, snapshot_date FROM mart.kpi_snapshot WHERE scope = 'auxen' AND run_id = :r"), {"r": run}).all()
        return {k: v for k, v, _ in rows}, f"SQL values from mart.kpi_snapshot, pipeline run {run}, as of {rows[0][2]}."
    except Exception as exc:                                    # the workbook must still build without a database
        return None, f"No SQL values (database not reachable: {type(exc).__name__})."


def build_workbook(out_path: Path = OUT_PATH, data_dir: Path = AUXEN_DIR, sql_values: dict | None = None, sql_note: str | None = None) -> Path:
    leads = read_csv_rows(Path(data_dir) / LEADS.file_name, LEADS)
    projects = read_csv_rows(Path(data_dir) / PROJECTS.file_name, PROJECTS)
    costs = read_csv_rows(Path(data_dir) / COSTS.file_name, COSTS)
    if sql_values is None and sql_note is None:
        sql_values, sql_note = sql_snapshot_values()
    settings = get_settings()

    wb = Workbook()
    readme = wb.active
    readme.title = "README_Lineage"
    for name, contract, rows in (("Raw_Leads", LEADS, leads), ("Raw_Projects", PROJECTS, projects), ("Raw_Costs", COSTS, costs)):
        ws = wb.create_sheet(name)
        _header(ws, 1, contract.column_names)
        for r, row in enumerate(rows, 2):
            for c, v in enumerate(row, 1):
                ws.cell(row=r, column=c, value=v)
        ws.freeze_panes = "A2"
        _widths(ws, {get_column_letter(c): 16 for c in range(1, len(contract.columns) + 1)})
    lookup = wb.create_sheet("Lookup_Map")
    _lookup(lookup, settings.internal_hourly_rate_inr, load_gates())
    _cleaned_leads(wb.create_sheet("Cleaned_Leads"), len(leads), len(projects))
    _cleaned_projects(wb.create_sheet("Cleaned_Projects"), len(projects), len(costs))
    _lead_source_analysis(wb.create_sheet("Lead_Source_Analysis"), len(leads))
    _revenue_analysis(wb.create_sheet("Revenue_Analysis"), len(projects), _months(projects))
    _financial_analysis(wb.create_sheet("Financial_Analysis"), len(projects))
    _owner_sheet(wb.create_sheet("Pivot_Reports"), "Pivot reports", "PivotTables (leads, qualified, win rate, revenue, service mix) with slicers for date, source, service and client type, plus pivot charts.")
    _owner_sheet(wb.create_sheet("MIS_Monthly"), "Monthly MIS", "A monthly MIS table: Power Query import of auxen_leads_clean.csv plus formulas.")
    _dashboard(wb.create_sheet("Dashboard"), len(leads))
    _reconciliation(wb.create_sheet("Reconciliation"), len(leads), len(projects), sql_values, sql_note or "")
    _readme(readme, _as_of(leads, projects), {"leads": len(leads), "projects": len(projects), "costs": len(costs)})

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out_path)
    return out_path


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    path = build_workbook()
    log.info("wrote %s", path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
