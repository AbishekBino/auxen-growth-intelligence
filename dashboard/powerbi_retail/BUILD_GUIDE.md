# Power BI report 2: Retail (build guide)

You build the `.pbix` in Power BI Desktop. The repo gives you the measures (`measures.dax`, `export_cards.dax`), the theme (`theme.json`), the
check queries (`verification.sql`), the forecast files (made by `powerbi_forecast.py`) and a checker (`powerbi_checks.py`).
Save the report as `dashboard/powerbi_retail/retail_report.pbix`. It is never committed (`*.pbix` is in `.gitignore`).

Data: the public UCI online retail file, money in GBP. No Auxen data, no GA4, no Criteo on this report.

Rules:
- Every number must match `verification.sql`. If it does not, the report is wrong until proven otherwise.
- The forecast page draws files made by Python. Power BI itself forecasts nothing (do not use the built-in Analytics forecast).
- Show the backtest error next to the forecast. Never say a forecast is "accurate" or "reliable": say how far off past forecasts were.
- Never show a customer number in a visual. Segments and cohorts only.
- The last month in the data (December 2011) is partial. The measures return blank for it where a comparison would mislead, and a note says so.

Time needed: about 3 hours.

---

## 1. Make the forecast files first

From the repo folder (venv active, database running, retail loaded and `build-marts` done):

```powershell
python -m auxen_growth.report.powerbi_forecast
```

Expected: `24 complete months used`, the model shown, its backtest error, and 3 forecast months. It writes two small files:
`dashboard\powerbi_retail\data\forecast_chart.csv` and `dashboard\powerbi_retail\data\backtest_metrics.csv`.
If it prints `INSUFFICIENT DATA`, nothing is written and page 3 must say "insufficient data" instead of showing a forecast.
Paste me the printed output: I need it for the text on page 3.

## 2. Connect and load

1. Power BI Desktop > **Home > Get data > More > Database > PostgreSQL database**. Use the same server (`localhost:5433`, the port in your `.env`),
   database `auxen_growth`, **Import**, and the same user and password as the Auxen report.
2. Navigator > schema `mart`, tick these 8 and click **Transform Data** (not Load):
   `fact_sales_line`, `dim_date`, `dim_country`, `v_retail_cohort_retention`, `v_retail_rfm_segments`, `v_retail_country_revenue`,
   `v_retail_monthly_revenue`, `v_retail_returns`.
3. In Power Query, select `fact_sales_line` > **Home > Choose columns** > keep `invoice_no`, `customer_key`, `date_key`, `country_key`, `line_amount`,
   `is_return`. Untick the rest (it has about 1 million rows, and the extra columns only make the file slow). **Close & Apply**.
4. Load the two forecast files: **Get data > Text/CSV** > `dashboard\powerbi_retail\data\forecast_chart.csv` > **Transform Data**. Check the types:
   `month` = Date, `actual`, `forecast`, `low`, `high`, `baseline_forecast` = Decimal number, the rest Text. Close & Apply.
   Repeat for `backtest_metrics.csv`: `mae`, `smape` Decimal, `scored_points`, `folds`, `fit_failures` Whole number, `is_baseline`, `recommended` True/False.
5. Check the table names are exactly `forecast_chart` and `backtest_metrics` (rename in the Data pane if the query names differ). The measures use these names.

## 3. Model

Model view:
1. Delete any relationship Power BI guessed between the `v_*` tables and anything else. The views and the two CSV tables stay standalone.
2. Create two relationships (Many to one, single direction):

   | From (many) | To (one) |
   |---|---|
   | `fact_sales_line[date_key]` | `dim_date[date_key]` |
   | `fact_sales_line[country_key]` | `dim_country[country_key]` |

3. `dim_date` > **Table tools > Mark as date table** > `date_value`. Sort `dim_date[month_name]` by `month_number`.
4. Hide the key columns in the report view (every `*_key`, `invoice_no`).
5. Check row counts against SQL: `SELECT COUNT(*) FROM mart.fact_sales_line`.

## 4. Measures

1. **Enter data** > name the table `_Measures` > Load.
2. Paste every block of `measures.dax` into `_Measures` (**Table tools > New measure**), top to bottom. 28 measures.
3. Formats: percentages (`Return Rate %`, `Repeat Customer Rate`, `Revenue MoM %`, `Revenue YoY %`, `Cohort Retention %`) = Percentage, 1 decimal.
   GBP measures (`Net Revenue`, `Gross Sales`, `Returns Value`, `AOV`, `Revenue ...`, `Actual/Forecast ... Revenue`, `Segment Revenue`, `Backtest MAE GBP`) = Currency, £, 0 decimals (`AOV` 2 decimals).
   `Backtest sMAPE %` = Decimal, 1 decimal, with a "%" in the title (it is already a percent number, do not use the Percentage format).
4. Check the text against the warehouse:

   ```powershell
   python -m auxen_growth.report.powerbi_checks retail dax
   ```
   Expected: `28 measure(s) checked, 0 problem(s)`.
5. **Theme:** View > Themes > Browse > `dashboard/powerbi_retail/theme.json`. Canvas 16:9. Add 3 pages: `1 Retail Executive`, `2 Customers and Retention`, `3 Revenue Trend and Forecast`.
6. Every page: title text box, an "As of" card using `Last Sales Date` (format `d mmm yyyy`), and a "Data: n =" card showing `Orders`.

## 5. Page 1: Retail Executive (check R1, R2, R3, R5)

| # | Visual | Fields |
|---|---|---|
| 1 | Cards x6 | `Net Revenue`, `AOV`, `Orders`, `Active Customers`, `Return Rate %`, `Repeat Customer Rate` |
| 2 | Column chart "Net revenue by month" | axis `dim_date[month_start]` (use the field itself, not the date hierarchy), value `Net Revenue`. Filter the visual to months where `Net Revenue` is not blank |
| 3 | Line "Return rate by month" | axis `v_retail_returns[month]`, value `return_rate_pct` |
| 4 | Filled map | location `v_retail_country_revenue[country_name]`, size/color `net_revenue` |
| 5 | Bar "Top 10 countries" | `country_name`, `net_revenue`; visual filter Top N = 10 by `net_revenue` |
| 6 | Text box "Data note" | "December 2011 is a partial month (data ends on [date]). Customer counts exclude guest orders (no customer id)." |

Notes:
- The map may leave out "Unknown" or "EIRE": that is normal. Say so under the map. One country (the United Kingdom) dominates revenue: read the share from R3 and write it in the data note.
- Do not add a slicer on country: `v_retail_*` view visuals do not respond to it. Put one text line saying "country and month slicers affect the cards and the monthly chart only".

## 6. Page 2: Customers and Retention (check R6, R7, R8)

| # | Visual | Fields |
|---|---|---|
| 1 | Cards | `Segment Customers`, `RFM Gate` (shows OK or Insufficient n), `Repeat Customer Rate` |
| 2 | Bar "Customers by segment" | `v_retail_rfm_segments[segment]`, `customers` |
| 3 | Bar "Revenue by segment" | `segment`, `revenue` |
| 4 | Table "Segment profile" | `segment`, `customers`, `revenue`, `avg_recency_days`, `avg_frequency`, `avg_monetary` |
| 5 | Matrix "Cohort retention" | rows `v_retail_cohort_retention[cohort_month]`, columns `month_index`, values `Cohort Retention %` |

Cohort matrix settings: Format > Cell elements > Background color > gradient (light to dark blue). Format > Row subtotals and Column subtotals off. Format `cohort_month` as `mmm yyyy`.
Rows that have no customer in a later month are blank, not 0. Add the note: "blank = no returning customer recorded for that month". Month 0 is always 100%.

Segment names come from `config/rfm_segments.yaml`. Scores are quintiles of the customers, so every segment size is a consequence of those rules. Do not write "best customers" claims beyond what the table shows.

## 7. Page 3: Revenue Trend and Forecast (check R4)

**Trend (top half)**
1. Line chart: axis `dim_date[month_start]`, values `Net Revenue` and `Revenue Rolling 3M`. Filter the visual to months where `Net Revenue` is not blank.
2. Table: `month_start`, `Net Revenue`, `Revenue MoM %`, `Revenue YoY %`, `Revenue YTD`. The first 12 months have no YoY (blank is correct) and the partial last month shows blank on purpose.
3. Check 3 rows against R4 (`mom_pct`, `yoy_pct`, `ytd_revenue`).

**Forecast (bottom half)**
1. Line chart: axis `forecast_chart[month]` (the field, not a hierarchy), values `Actual Revenue`, `Forecast Revenue`, `Baseline Forecast`, `Forecast Low`, `Forecast High`.
   Style: actual = solid dark line; forecast = orange; baseline = grey dashed; low and high = thin dotted orange.
2. Cards `Backtest sMAPE %` and `Backtest MAE GBP`, titled "Backtest error of the model shown".
3. Table from `backtest_metrics`: `model_label`, `smape`, `mae`, `scored_points`, `folds`, `is_baseline`. Sort by `smape`.
4. Text box under the chart, in plain words. Write it AFTER you have run step 1 and have the real numbers. It must say:
   - the model shown and its backtest sMAPE and MAE, with the number of scored points,
   - whether a simple baseline beat it (the table shows this),
   - "backtest folds overlap heavily, so differences between models are weak evidence",
   - "the range is an 80 percent range and assumes the future behaves like the past",
   - "December 2011 is a partial month, so the forecast starts at the month the data stopped in".
   Do not write "accurate" or "reliable". Do not copy example numbers from anywhere else.

## 8. Bookmarks and navigation

1. Page navigator on every page (Insert > Buttons > Navigator > Page navigator), same position.
2. One bookmark `Retail reset` (page 1, no filters) and a button for it, as on the Auxen report.

## 9. Verify (R-08 step for retail)

1. Print what the cards should show:

   ```powershell
   python -m auxen_growth.report.powerbi_checks retail expected
   ```
2. In Power BI, with no slicer active: **Modeling > New table** > paste the block of `export_cards.dax` > Enter. Hidden page `Export` with a Table visual of `kpi` and `value`
   (`value` = Don't summarize) > **...** > **Export data** > Summarized data > CSV. Save it as `dashboard\powerbi_retail\pbi_card_values.csv`.
3. Compare:

   ```powershell
   python -m auxen_growth.report.powerbi_checks retail compare dashboard\powerbi_retail\pbi_card_values.csv
   ```
   Expected: `6 of 6 match`. A `DIFF` means a measure or relationship differs from SQL: fix the report, not the check.
4. Check by eye 2 or 3 numbers per page against `verification.sql` (R3 countries, R4 months, R6 segments, R7 cohorts).
5. Common causes of a DIFF: `Active Customers` using DISTINCTCOUNT instead of DISTINCTCOUNTNOBLANK (guest orders count as one extra customer),
   a slicer left on, `Orders` counting return invoices (the `is_return = FALSE()` filter missing), or a relationship pointing the wrong way.

## 10. Troubleshooting

| Problem | Fix |
|---|---|
| Load is very slow or the file is huge | You skipped step 2.3. Keep only the 6 columns of `fact_sales_line`. |
| Months run to 2030 | The visual needs a filter: `Net Revenue` is not blank (`dim_date` is a calendar to 2030). |
| `Revenue MoM %` blank for the last month | Correct: December 2011 is partial. |
| Forecast chart shows only dots | Set the X-axis to **Categorical** (Format > X axis > Type) or make `month` a Date, not a hierarchy. |
| Map blank | File > Options > Security > allow map and filled map visuals. |
| Cohort matrix shows 100% only in month 0 | Correct. Later months are the share of that cohort who came back. |

## 11. What you may claim

- OK: "Built a 3-page Power BI report on public retail data: executive KPIs, RFM segmentation, cohort retention, MoM/YoY/YTD/rolling 3M, and a 3-month forecast shown with its backtest error. Numbers reconciled to SQL."
- Only after step 9 shows all `OK` may you say "reconciled to SQL".
- Not OK: calling the forecast accurate, ranking forecasting models as if the evidence were strong, or any claim about customers as individuals.
