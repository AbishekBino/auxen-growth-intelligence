# Excel build guide: the parts YOU build

The builder (`python -m auxen_growth.excel.build_workbook`) made the formula sheets. This guide covers the three sheets that are yours:
**Pivot_Reports**, **MIS_Monthly** and **Dashboard**. Build them yourself in Excel desktop; that is what makes the skills real.

Do not describe PivotTables, slicers or Power Query on your resume or in interviews until you have built them and can explain each step.
Never write a finding or a recommended action before you have looked at the real numbers.

## 0. Before you start

1. Use **Excel desktop** (Microsoft 365 or Excel 2021 or later). Power Query authoring is not in Excel for the web or Google Sheets.
2. Run these in PowerShell from the project folder, in this order:
   ```powershell
   python -m auxen_growth.pipeline build-marts
   python -m auxen_growth.pipeline snapshot
   python -m auxen_growth.excel.export_clean_leads
   python -m auxen_growth.excel.build_workbook
   ```
   The third line writes `excel\auxen_leads_clean.csv`. The fourth writes `excel\Auxen_Analytics_Workbook.xlsx` and fills the SQL column on `Reconciliation`.
3. Open the workbook in Excel. Click **Enable Editing**. Press **Ctrl+S** once so the formulas get stored results.
4. Check `Reconciliation`: the Status column should say OK on every row. If a row says DIFF, find out why before you build on top of it.
5. Keep the workbook and the CSV off GitHub. Add these lines to `.gitignore`:
   ```
   excel/*.xlsx
   excel/auxen_leads_clean.csv
   ```
6. Small data warning: your real data is small (about 28 leads). Show `n` on every chart and never write "significant" or a trend from a handful of rows.

---

## 1. Pivot_Reports (PivotTables, slicers, pivot charts)

All PivotTables use the Excel Table **tblLeads** on the `Cleaned_Leads` sheet (cleaned by formulas, not the raw sheet).
Helper columns for this: `lead` (always 1), `won` (1 or 0), `qualified` (1 or 0), `is_decided` (1 or 0).

### 1.1 First PivotTable: leads by source

1. Go to `Pivot_Reports`. Delete the "NOT BUILT YET" text in A1:A5 (or leave it above row 8 and work lower).
2. Click cell **A8**. **Insert > PivotTable > From Table/Range**. Table/Range: `tblLeads`. Choose **Existing Worksheet**, location `Pivot_Reports!$A$8`. OK.
3. Drag **source** to Rows. Drag **lead** to Values (it shows "Sum of lead", which is the lead count). Rename it: click the field in Values > Value Field Settings > Custom Name `Leads`.
4. Drag **qualified**, **won** and **is_decided** to Values (all Sum). Rename them `Qualified`, `Won`, `Decided`.

### 1.2 Rates as calculated fields

1. Click inside the PivotTable. **PivotTable Analyze > Fields, Items & Sets > Calculated Field**.
2. Name `qualified_rate`, Formula `= qualified / lead`. Add.
3. Name `win_rate`, Formula `= won / lead`. Add.
4. Name `decided_win_rate`, Formula `= won / is_decided`. Add.
5. Tick all three new fields so they appear in Values. Right-click each > **Number Format** > Percentage, 1 decimal.
6. Where `Decided` is 0 the decided win rate shows #DIV/0!. In **PivotTable Analyze > Options > Layout & Format** tick **For error values show** and type `n/a`.

### 1.3 More PivotTables (each in its own place on the sheet, leave a few empty rows between)

| PivotTable | Rows | Values | Note |
|---|---|---|---|
| Leads by month | `month` | Leads | Shows the trend. With few rows, do not read a trend into it. |
| Revenue by service | `service` | Sum of `cohort_revenue_inr` (rename `Revenue (cohort basis)`) | Cohort basis: revenue of projects linked to leads created in each group. |
| Service mix | `service` | Leads, then right-click a value > **Show Values As > % of Grand Total** | Share of leads per service. |
| Win rate by client type | `client_type` | Leads, Won, `win_rate` | `unknown` means the field was empty. |
| Leads by channel group | `channel_group_xlookup` or `channel_group` | Leads, Won | Use `channel_group` (it works in every Excel version). |

For each: Insert > PivotTable > tblLeads > Existing Worksheet. Give each PivotTable a name: PivotTable Analyze > PivotTable Name (for example `pvt_source`).

### 1.4 Slicers (filters you click)

1. Click inside the first PivotTable. **PivotTable Analyze > Insert Slicer**. Tick `source`, `service`, `client_type`. OK.
2. Click inside it again. **PivotTable Analyze > Insert Timeline**. Tick `created_date`. OK. This is the date filter.
3. Connect each slicer to **every** PivotTable: right-click a slicer > **Report Connections** > tick all PivotTables. Do the same for the timeline (select it > **Timeline > Report Connections**).
4. Test: click `whatsapp` in the source slicer. Every PivotTable should change. Click the clear-filter icon in the slicer to reset.

### 1.5 Pivot charts

1. Click inside "Leads by source". **PivotTable Analyze > PivotChart > Clustered Column**. Show only Leads and Won series (the rate fields are on a different scale; put rates in their own chart or a table).
2. Add a second chart from "Leads by month" (Line or Column) and a third from "Service mix" (Bar). Give each chart a title that states what it is and the n, for example `Leads by source (n = 28)`.
3. Click the chart > **PivotChart Analyze > Field Buttons** and hide the buttons if they clutter the picture.

---

## 2. MIS_Monthly (Power Query + formulas)

### 2.1 Connect to the clean CSV (this is the Power Query part)

1. Go to the `MIS_Monthly` sheet (delete the "NOT BUILT YET" text).
2. **Data > Get Data > From File > From Text/CSV**. Pick `excel\auxen_leads_clean.csv`. Click **Transform Data** (not Load).
3. In the Power Query window, open **Home > Advanced Editor**. Delete what is there and paste **Query 1** below. Change the path on the first line if your project is somewhere else. Click **Done**.
4. Rename the query (right side, Properties > Name) to `Leads_Clean`.
5. **Home > Close & Load To...** > choose **Only Create Connection** (not a table). OK.

**Query 1: `Leads_Clean`** (set types, trim and clean text, derive the month, remove duplicates)

```m
let
    CleanLeadsPath = "D:\Desktop\auxen-growth-intelligence\excel\auxen_leads_clean.csv",
    Source = Csv.Document(File.Contents(CleanLeadsPath), [Delimiter = ",", Columns = 13, Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Promoted = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Typed = Table.TransformColumnTypes(Promoted, {
        {"lead_id", type text}, {"created_date", type date}, {"source", type text}, {"channel_group", type text},
        {"service_interest", type text}, {"client_type", type text}, {"qualified", Int64.Type}, {"outcome", type text},
        {"outcome_date", type date}, {"days_to_close", Int64.Type}, {"is_decided", Int64.Type}, {"won", Int64.Type},
        {"cohort_revenue_inr", type number}}, "en-US"),
    Trimmed = Table.TransformColumns(Typed, {
        {"lead_id", each Text.Clean(Text.Trim(_)), type text}, {"source", each Text.Lower(Text.Clean(Text.Trim(_))), type text},
        {"service_interest", each Text.Lower(Text.Clean(Text.Trim(_))), type text}, {"outcome", each Text.Lower(Text.Clean(Text.Trim(_))), type text}}),
    AddMonth = Table.AddColumn(Trimmed, "month", each Date.ToText([created_date], "yyyy-MM"), type text),
    NoDuplicates = Table.Distinct(AddMonth, {"lead_id"})
in
    NoDuplicates
```

### 2.2 The monthly table

1. **Data > Get Data > From Other Sources > Blank Query**. **Home > Advanced Editor**. Paste **Query 2**. Done.
2. Rename it `MIS_Month`. **Close & Load To...** > **Table** > **Existing worksheet** `=MIS_Monthly!$A$8`. OK.
3. Excel creates a table. Click inside it, **Table Design > Table Name**, type `tblMIS`.

**Query 2: `MIS_Month`** (one row per month)

```m
let
    Source = Leads_Clean,
    Grouped = Table.Group(Source, {"month"}, {
        {"leads", each Table.RowCount(_), Int64.Type},
        {"qualified", each List.Sum([qualified]), Int64.Type},
        {"won", each List.Sum([won]), Int64.Type},
        {"decided", each List.Sum([is_decided]), Int64.Type},
        {"cohort_revenue_inr", each List.Sum([cohort_revenue_inr]), type number}}),
    Sorted = Table.Sort(Grouped, {{"month", Order.Ascending}})
in
    Sorted
```

### 2.3 Formulas next to the table

Type these in the three empty cells just to the right of the table headers (type the header in row 8, then the formula in row 9; the table fills the column down by itself):

| Header (cell G8, H8, I8, J8) | Formula in row 9 |
|---|---|
| `qualified_rate_pct` | `=IFERROR(ROUND(100*[@qualified]/[@leads],1),"")` |
| `win_rate_pct` | `=IFERROR(ROUND(100*[@won]/[@leads],1),"")` |
| `decided_win_rate_pct` | `=IFERROR(ROUND(100*[@won]/[@decided],1),"")` |
| `leads_mom_pct` | `=IFERROR(ROUND(100*([@leads]-OFFSET([@leads],-1,0))/OFFSET([@leads],-1,0),1),"")` |

Number of leads behind each month is the `leads` column: read every percent together with it.

### 2.4 Refreshing

When the data changes: run the four PowerShell commands from step 0.2, then in Excel **Data > Refresh All**. The Power Query tables update; your formulas keep working.

---

## 3. Dashboard (one page)

The six KPI cards at the top are already there (they are formulas that read the `Reconciliation` sheet, so nothing is typed by hand).
You add the charts, the slicers and the recommended action.

1. Go to `Dashboard`. Turn off gridlines (**View**, untick **Gridlines**).
2. Look at the cards (row 5 to 7). Each shows a number and its n underneath. A card that shows `n/a` has no data behind it.
3. **Charts**: on `Pivot_Reports` click a pivot chart, press **Ctrl+C**, go to `Dashboard`, click cell **A12**, press **Ctrl+V**. Do this for the three charts and arrange them in a row.
4. **Slicers**: on `Pivot_Reports` click a slicer, press **Ctrl+X**, go to `Dashboard`, press **Ctrl+V**. Then check **Report Connections** (right-click the slicer) still ticks every PivotTable.
5. **Recommended action**: click cell **A41** and replace "(not written yet)" with your text. Write it **last**, after you have looked at the real numbers, in this shape: what you saw (with n), what you will change, what you will measure next. If the numbers are too few to support an action, say so: "Not enough data yet (n = 28 leads); keep logging leads and qualification dates."
6. Footnote for any cost figure: "Cost proxy uses an internal hourly rate of the INTERNAL_HOURLY_RATE_INR value (assumption D8)."
7. Check the page fits on one screen at 100% zoom and the text is readable.

---

## 4. Final checks and what you can say

- [ ] `Reconciliation`: every row says OK (a row that says `OK (no data in either)` is fine: it means there is no data yet, for example no cost rows). Each DIFF must be explained in `docs/assumptions.md`.
- [ ] No `#NAME?` or `#REF!` anywhere. If `#NAME?` appears in the `channel_group_xlookup` column, your Excel is too old for XLOOKUP; the `channel_group` column next to it still works.
- [ ] Slicers change every PivotTable.
- [ ] `MIS_Monthly` refreshes with **Data > Refresh All** and the formulas still work.
- [ ] Workbook saved in Excel at least once (so `reconcile.py` can read the stored values later).

Only after you have done these can you truthfully say you built PivotTables with slicers, a Power Query import (type changes, trim and clean, derived month, duplicate removal) and an Excel dashboard.

## Troubleshooting

| Problem | Fix |
|---|---|
| Power Query says the file was not found | The path on the first line of Query 1 is wrong. Copy the full path of `auxen_leads_clean.csv` (Shift + right-click the file > Copy as path) and paste it between the quotes. |
| `Expression.Error: column ... not found` | The CSV was not re-exported. Run `python -m auxen_growth.excel.export_clean_leads` again. |
| PivotTable shows old numbers | **Data > Refresh All**. |
| A date column loads as text | In Power Query click the column header icon > Date, using locale English (United States). |
| Calculated field is greyed out | Click inside the PivotTable body first, not on the empty sheet. |
