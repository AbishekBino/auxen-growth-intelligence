# Tableau Public: executive page (build guide)

You build the workbook in Tableau Public Desktop. The repo gives you the extract files (`dashboard/tableau/extracts/*.csv`), made by
`python -m auxen_growth.report.make_tableau_extracts`, and this guide. The workbook is yours: nothing here claims it was built for you.

Two dashboards, both small:
1. **Auxen Growth: executive page** (aggregated Auxen extracts)
2. **Retail: executive view** (optional, public UCI data, totals only)

Rules:
- Only the files in `dashboard/tableau/extracts/` go into Tableau. Never connect Tableau to the database, to the lead CSV, or to any other file.
  A public workbook's data can usually be downloaded, so what is in it is public.
- Every number on screen must equal the value in the matching CSV (section 7).
- No claim stronger than the data allows. Small n is written on the page. No "significant", no channel or service rankings.
- Tableau Public Desktop is for non-commercial and portfolio use (check the licence text in the app).

Time needed: about 3 hours.

---

## 0. Before you start: what the Auxen data can and cannot show

Read this first, because it decides what you draw. From the real extract files:

| Fact | Consequence on the page |
|---|---|
| 28 leads, 22 decided (10 won, 12 lost) | The decided win rate is 45.5% with n = 22. Say "n = 22" next to it. |
| Qualified: 0 and Proposal sent: 0 in `auxen_funnel.csv` | These stages were **not recorded**, they are not "zero people qualified". Do not draw a four-stage funnel. Draw Lead vs Won only and add the note in step 3.2. |
| `qualified_rate_pct` = 0.0 | Do not show it as a tile. Show a grey tile "Qualified rate: not recorded". |
| `gross_margin_pct` and `save_share_rate_pct` are blank | No tile. Add one line in the footer: "Margin and content metrics need cost and post data (not recorded yet)." |
| Revenue is blank for 2026-09 and 2026-10 | Correct: fewer than 3 won deals in each month, so the privacy rule hides it. Show a note, never a 0. |
| Revenue by service has 3 rows: web_dev (4 projects), graphic_design (3), "Other (small groups)" (5) | Other = every service with fewer than 3 projects, merged. Say so in a caption. |
| Every month has `sufficient_n = False` (fewer than 10 decided deals) | Colour the monthly marks light grey-blue and add the caption "descriptive only, n below 10 per month". |

---

## 1. Install and connect

1. Install **Tableau Public** (the free desktop app) and create a Tableau Public account (you need it to publish).
2. Open the app. **Connect > Text file** > `D:\Desktop\auxen-growth-intelligence\dashboard\tableau\extracts\auxen_kpis.csv`.
3. On the Data Source tab, check the types: `value` and `n` = Number (decimal), `as_of` = Date, `sufficient_n` = Boolean.
4. Add the other Auxen files as **separate data sources** (Data > New Data Source > Text file): `auxen_funnel.csv`, `auxen_monthly_trend.csv`,
   `auxen_revenue_by_service.csv`. Do not join them. Check `month` is a Date, `leads` etc. Number (whole), `revenue_hidden_small_n` Boolean.
5. Keep the connection type as **Extract** (the default for text files is Live; choose Extract so the data is inside the workbook).

## 2. Theme

Use the same colours as the Power BI reports: dark blue `#1F3A5F`, mid blue `#3B6EA5`, light blue `#7FA8D1`, orange `#E07A3F` (highlights only), grey `#9AA5B1`.
Font: Segoe UI (or Tableau Book). Dashboard size: **Fixed, 1200 x 900**.

## 3. Build the sheets (Auxen)

For each sheet: click a new worksheet tab at the bottom, then rename it (right-click the tab).

### 3.1 KPI tiles (4 sheets: `Tile Leads`, `Tile Decided Win`, `Tile Cohort Revenue`, `Tile Win Rate`)
Data source: `auxen_kpis`.
1. Drag `kpi` to **Filters** > pick one value (`leads`, `decided_win_rate_pct`, `cohort_revenue_inr`, `win_rate_pct`).
2. Drag `value` to **Text** on the Marks card. Right-click the pill > Format > Number: Number (custom), 0 decimals for leads, 1 decimal for the rates,
   and a prefix `₹` for revenue (custom format `"₹"#,##0`). Add a `%` suffix for the two rates (custom `0.0"%"`).
3. Drag `label` to **Text** as well, then edit the Text mark: label in small grey, value large (28 pt) dark blue.
4. Drag `n` to **Detail**, then add it to the text as a third line `n = <n>` (edit Text: Insert > n).
5. Hide the headers (right-click the field pill > Hide Header), switch the view to **Entire View**.

### 3.2 `Funnel` (Lead vs Won)
Data source: `auxen_funnel`.
1. Rows: `stage`. Columns: `SUM(leads)`. Filter `stage` to **Lead** and **Won** only.
2. Sort descending, colour dark blue, label the bars (Marks > Label > Show).
3. Add the caption as a text box under the sheet on the dashboard: "Qualified and proposal stages were not recorded in the source data, so only Lead and Won are shown."

### 3.3 `Monthly trend`
Data source: `auxen_monthly_trend`.
1. Columns: `MONTH(month)` (Month, not Year). Rows: `SUM(leads)` as bars.
2. Drag `decided_win_rate_pct` to Rows (second axis), mark type **Line with circles**. Right-click the axis > Dual axis, synchronise if asked, keep axes independent.
3. Colour: drag `sufficient_n` to **Color** on the bars, set True = dark blue, False = light grey-blue. All your months are False, so all bars are light: that is correct.
4. Tooltip: `month`, `leads`, `decided`, `won`, `lost`, `decided_win_rate_pct`. Edit the tooltip to say "decided n = <decided>".
5. Caption on the dashboard: "Months are by lead creation date. n below 10 decided deals per month: descriptive only."

### 3.4 `Revenue by month` (optional, small)
1. Columns `MONTH(month)`, Rows `SUM(cohort_revenue_inr)`.
2. Months with a blank revenue show no bar. Add the caption: "September and October revenue is hidden: fewer than 3 won deals each (privacy rule)."

### 3.5 `Revenue by service`
Data source: `auxen_revenue_by_service`.
1. Rows: `service`. Columns: `SUM(revenue_inr)`. Sort descending. Label: `SUM(revenue_inr)` and `share_pct` (Marks > Label).
2. Caption: "Other (small groups) = services with fewer than 3 projects, merged. n = 12 projects."

### 3.6 Recommendation callout (a text box on the dashboard, not a sheet)
Write it from your own reading of the numbers. A draft that is true for the files you have now:

> **Recommended action:** Start recording the qualified flag, the proposal date and project costs. Without them the funnel drop-off, the qualified rate, gross margin and acquisition cost cannot be measured. What the data does show (descriptive only): 28 leads, 10 won and 12 lost, a decided win rate of 45.5% (n = 22), and 8 leads per month in July and August against 6 in September and October. No source or service can be ranked: each has fewer than 10 records.

Check every number in it against `auxen_kpis.csv` and `auxen_monthly_trend.csv` before you keep it. If your data changes, rewrite it.

## 4. Auxen dashboard

1. New Dashboard tab > Size: Fixed 1200 x 900. Name it `Auxen Growth Executive`.
2. Layout (use Tiled containers): top row = title text box ("Auxen Growth: executive page", subtitle "As of [as_of date]" typed from the CSV, here 28 Oct 2026) and the grey tile "Qualified rate: not recorded".
   Second row = the four tiles side by side. Third row = `Funnel` and `Revenue by service`. Fourth row = `Monthly trend` (full width). Bottom = recommendation callout and the footer.
3. Footer text (small grey): "Source: Auxen's own lead and project records, aggregated. Groups under 3 records are merged and revenue under 3 deals is hidden. Margin and content metrics need data that is not recorded yet. Money in INR."
4. Add Dashboard > Actions only if you want filtering. It is not needed. Keep it simple.

## 5. Retail executive view (optional, second dashboard)

Data sources (new, text files): `retail_kpis.csv`, `retail_monthly_revenue.csv`, `retail_country_revenue.csv`.
1. Six tiles from `retail_kpis` the same way as section 3.1: `net_revenue_gbp` (£, 0 dp), `orders`, `active_customers`, `aov_gbp` (£, 2 dp), `return_rate_pct`, `repeat_customer_rate_pct`.
2. `Retail revenue`: Columns `MONTH(month)`, Rows `SUM(net_revenue)`, bar. Colour `is_partial_month` (True = orange) and add the caption "December 2011 is partial: the data ends on 9 December 2011."
3. `Top countries`: Rows `country_name`, Columns `SUM(net_revenue)`, filter Top 10 by net_revenue. Label with `share_pct`.
4. Footer: "Data: Online Retail II, Daqing Chen, UCI Machine Learning Repository, CC BY 4.0. Totals only, GBP."
5. Dashboard name `Retail Executive`, Fixed 1200 x 800.

## 6. Publish

1. Check which save options your version offers: **File > Save to Tableau Public As...**. (Tableau Public Desktop saves to your public profile. If your version also offers a local save, use it for a backup copy and keep it out of Git, like the `.pbix` files.)
2. Sign in, name the workbook `Auxen Growth Intelligence: Executive Dashboards`. Wait for the browser to open the published page.
3. Click **Edit details** (the pencil near the title) and:
   - untick **Show Download** / allow data download, if the option is there. This is an extra guard. The privacy rule is the real protection because the extracts are already aggregated;
   - write a short description: what the page shows, that the data is aggregated, and the retail credit line.
4. Copy the URL of the published dashboard.
5. Hosted-link check (test T-25): open the URL in a **private/incognito window**. It must open without signing in. Click through both dashboards. Open
   **Download > Data** if the button is still shown: the file must contain only aggregated rows (a few lines per file, no ids).
6. Save the URL in `docs/assumptions.md` under a heading "Hosted dashboard", and send it to me. The README, LinkedIn Featured and the resume get it in a later stage.

## 7. Verify the numbers (every tile equals its CSV)

| Where | Must show |
|---|---|
| Tile Leads | 28 (n = 28) |
| Tile Decided Win | 45.5% (n = 22) |
| Tile Cohort Revenue | ₹68,000 (n = 28) |
| Tile Win Rate | 35.7% (n = 28) |
| Funnel | Lead 28, Won 10 |
| Monthly trend | Leads 8, 8, 6, 6 (Jul to Oct 2026); decided win rate 50.0, 37.5, 50.0, 50.0 |
| Revenue by month | Jul ₹28,000, Aug ₹22,000, Sep and Oct empty |
| Revenue by service | web_dev ₹36,000, graphic_design ₹14,000, Other (small groups) ₹30,500; total ₹80,500 |
| Retail tiles | £18,942,645.83, 39,536, 5,853, £497.25, 3.6%, 72.3% |

If a number differs, the dashboard is wrong, not the CSV: check the aggregation (SUM vs AVG), the filter on `kpi`, and that you used the right data source.
Reconciliation with SQL: the CSV values come from the same SQL as the Power BI cards, which already match (10 of 10 and 6 of 6).

## 8. What you may claim

- OK: "Built and published a Tableau Public executive dashboard (Auxen aggregated extracts plus a retail view) with a privacy rule: groups under 3 records merged, revenue under 3 deals hidden."
- Only after step 6.5 passes: "hosted link opens without a login and contains no row-level data".
- Not OK: any statement that one source, service or month is better, a forecast, or "significant".
