# Power BI report 1: Auxen Growth (build guide)

You build the `.pbix` in Power BI Desktop. The repo gives you the measures (`measures.dax`, `export_cards.dax`), the theme (`theme.json`),
the check queries (`verification.sql`) and a checker (`powerbi_checks.py`). The `.pbix` itself is **never committed** (it is in `.gitignore`).
Save it as `dashboard/powerbi_auxen/auxen_growth.pbix`.

Rules for this report:
- Every number must match `verification.sql`. If it does not, the report is wrong until proven otherwise.
- No forecast page (the data is far below the 24 months the gate needs).
- Anything with a small n shows "Insufficient n". No "significant", no "proves".
- Never press "Publish to web" with this report: it holds client-level data. A screenshot or a PDF export of the finished pages is fine.

Time needed: about 3 to 4 hours the first time.

---

## 1. Connect to PostgreSQL

1. Start the database: `docker compose up -d` (from the repo folder) and check `python -m auxen_growth.pipeline --help` still works.
2. Power BI Desktop > **Home > Get data > More > Database > PostgreSQL database** > Connect.
3. Server `localhost:5432`, Database `auxen_growth`, **Data Connectivity mode: Import**. OK.
4. Credentials > **Database** tab: the user and password from your `.env` (`POSTGRES_USER`, `POSTGRES_PASSWORD`). Connect.
   - If it asks for Npgsql: install the "Npgsql" provider from the link in the error message, then restart Power BI.
   - If it says "SSL not supported", on the connect screen expand Advanced options or choose "Encrypt connection: off" for localhost.
5. In the Navigator open schema `mart` and tick these (each becomes one table):
   - Facts and dims: `fact_lead`, `fact_project`, `fact_post`, `dim_date`, `dim_channel`, `dim_service`
   - Views: `v_channel_scorecard`, `v_funnel_by_channel`, `v_funnel_by_service`, `v_funnel_by_client_type`, `v_funnel_by_region`,
     `v_stage_conversion`, `v_lost_reasons`, `v_service_profitability`, `v_client_concentration`, `v_content_performance`,
     `v_cycle_time`, `v_monthly_pipeline`, `v_kpi_alerts`, `experiment_result`
6. Click **Load** (not Transform). Do not load any `v_retail_*` view here; they belong to the other report.

## 2. Model (star schema)

Open **Model view** (the third icon on the left).

1. Delete any relationship Power BI guessed between the `v_*` views and anything else. The views stay standalone.
2. Create these relationships by dragging column onto column. Every one is **Many to one, single direction**, filter from the dimension to the fact:

   | From (many) | To (one) | State |
   |---|---|---|
   | `fact_lead[created_date_key]` | `dim_date[date_key]` | **active** |
   | `fact_lead[outcome_date_key]` | `dim_date[date_key]` | inactive (dashed) |
   | `fact_lead[channel_key]` | `dim_channel[channel_key]` | active |
   | `fact_lead[service_key]` | `dim_service[service_key]` | active |
   | `fact_project[start_date_key]` | `dim_date[date_key]` | **active** |
   | `fact_project[delivery_date_key]` | `dim_date[date_key]` | inactive |
   | `fact_project[service_key]` | `dim_service[service_key]` | active |
   | `fact_post[publish_date_key]` | `dim_date[date_key]` | active |

   Power BI makes the second relationship to `dim_date` inactive by itself; leave it that way.
3. Select `dim_date` > **Table tools > Mark as date table** > date column `date_value`.
4. In the Data view, select `dim_date[month_name]` > Column tools > **Sort by column** > `month_number`.
5. Hide the key columns from the report view (right click > Hide in report view): every `*_key`, `lead_id`, `project_id`, `post_id`.
6. Check each fact has a row count: Data view, click the table, the status bar shows rows. `fact_lead` should be the same number as
   `SELECT COUNT(*) FROM mart.fact_lead`.

## 3. Measures

1. Create a table to hold them: **Home > Enter data**, name it `_Measures`, one column, no rows needed (or one blank row), Load.
2. For every block in `measures.dax`: select `_Measures` > **Table tools > New measure** > paste the block (the part after the `--` comments,
   `Name = expression`) > press Enter. 33 measures. Work top to bottom, because later measures use earlier ones.
3. Set formats (select the measure > Measure tools):
   - `Win Rate`, `Decided Win Rate`, `Qualified Rate`, `Gross Margin %`, `ROI %`, `Leads MoM %`, `Leads 28d Change %`, `Save Share Rate`: **Percentage, 1 decimal**
   - Money measures (`Cohort Revenue INR`, `Booked Revenue INR`, `Avg Deal Value`, `Gross Profit INR`, `Direct Cost INR`,
     `Cost per Won Deal`, `Effective Hourly Rate`, `Profit After Labour INR`, `KPI Tree Check`, `KPI Tree Gap`): **Whole number**, thousands separator
   - `Median Days to Close`, `Median Hours Error %`: 1 decimal
4. Make the date measures use the data, not the clock: `Reference Date` is `MAX(fact_lead[created_date])`. Do not replace it with `TODAY()`.
5. The `Sufficient n` measure compares with 10. That number must equal `comparison_min_n` in `config/gates.yaml`
   (a test, `test_dax_small_n_constant_equals_the_gate_in_config`, fails if you change one and not the other).
6. Before building any visual, check the DAX text against the warehouse from PowerShell:

   ```powershell
   python -m auxen_growth.report.powerbi_checks dax
   ```
   Expected: `33 measure(s) checked, 0 problem(s)`. (If you add your own measures to `measures.dax`, the count goes up.)

## 4. Theme and page setup

1. **View > Themes > Browse for themes** > `dashboard/powerbi_auxen/theme.json`.
2. **Format page > Canvas settings**: Type = 16:9, 1280 x 720 (or Fit to page).
3. Add 5 pages and name them: `1 Executive`, `2 Funnel and Leakage`, `3 Channel and Geography`, `4 Service Profitability`, `5 Content and Experiment`.
4. Every page: a title text box (top left), a subtitle text box "As of" with the measure `Reference Date` (use a Card visual with the date format
   `d mmm yyyy`), and a "Data: n = ..." note in small grey text that shows `Leads` as a card. A reader must always see how much data is behind a page.

## 5. Page 1: Executive Growth Scorecard

| # | Visual | Fields | Check against |
|---|---|---|---|
| 1 | Card x6 | `Leads`, `Qualified Rate`, `Decided Win Rate`, `Cohort Revenue INR`, `Gross Profit INR`, `Cost per Won Deal` (CAC proxy) | V1 |
| 2 | KPI tree: 4 cards in a row with `x` between them | `Leads`, `Win Rate`, `Avg Deal Value`, then `KPI Tree Check` | V2 |
| 3 | Card under the tree | `KPI Tree Gap` (must be 0) | V2 |
| 4 | Slicers | `dim_date[month_name]` (or a Between slicer on `dim_date[date_value]`), `dim_channel[channel_code]`, `dim_service[service_code]` | n/a |
| 5 | Table "What changed vs prior 28 days" | `Leads Last 28 Days`, `Leads Prior 28 Days`, `Leads 28d Change %` | V3 |
| 6 | Table "Alert strip" | from `v_kpi_alerts`: `metric`, `current_value`, `previous_value`, `n`, `fired` | V3 |
| 7 | Text box "Recommended action" | see below | n/a |

Notes:
- Blank cards: `Cost per Won Deal` and `Gross Profit INR` are blank when no costs are recorded. That is correct. Set the card's
  **Format > Callout value > Show blank as** to `no cost data` instead of leaving it empty.
- Alert strip: add conditional formatting on `fired` (Format > Cell elements > Background color > Rules: `fired` is `true` > orange).
  Add a visual-level filter so the strip only shows rows with `fired = true`, and a text "No alert fired" if there are none (a card on
  `COUNTROWS(FILTER(v_kpi_alerts, v_kpi_alerts[fired]))` that you format to show 0 as "No alert fired").
- The three cards `Leads 28d Change %` etc. ignore the date slicer on purpose (the measure removes the date filter).
- **Recommended action**: write it only after the numbers are on the screen, from the real numbers. It has to state: the finding, its n, and
  what it does NOT prove. Source it from `docs/founder_memo.md` once that exists (Stage 18). Until then write a short note yourself, for example
  "Source A has the most leads (n = X). No source has 10 or more decided deals, so no ranking is claimed." Replace X by the real number.
  Do not copy this sentence if it is not true for your data.

## 6. Page 2: Lead Funnel and Leakage

| # | Visual | Fields | Check against |
|---|---|---|---|
| 1 | Funnel chart | from `v_stage_conversion`: category `stage_to`, value `reached_to` (or build from measures `Leads`, `Qualified Leads`, `Won Deals`) | V5 |
| 2 | Clustered bar "Leads and won by source" | `dim_channel[channel_code]` axis, values `Leads`, `Won Deals` | V4 |
| 3 | Clustered bar "by service" | `dim_service[service_code]`, values `Leads`, `Won Deals` | V4 (service view: `v_funnel_by_service`) |
| 4 | Clustered bar "by client type" | `fact_lead[client_type]`, values `Leads`, `Won Deals` | `v_funnel_by_client_type` |
| 5 | Bar "Lost reasons" | `v_lost_reasons[lost_reason]`, `n` | V6 |
| 6 | Matrix "Stage conversion" | rows `stage_from`, `stage_to`; values `conversion_pct`, `drop_off_count` | V5 |
| 7 | Slicers | `dim_channel[channel_code]`, `dim_service[service_code]`, `fact_lead[client_type]` | n/a |

Drill-through: create a new page `Lead details` (hidden). Add a table with `lead_id`, `created_date`, `outcome`, `lost_reason`, `quote_value_inr`,
`days_to_close`. Drag `dim_channel[channel_code]` into **Drill through > Add drill-through fields here**. Right-click a bar on page 2 >
Drill through > Lead details. (This page has row-level data: never publish it.)

Note: if `client_type` or `qualified_flag` is the same value on every row (all unknown / all false in the data), say so in a text box under the visual
("client type is not recorded") rather than showing a one-bar chart without explanation.

## 7. Page 3: Channel ROI and Geography

1. Table "Channel scorecard" from `v_channel_scorecard`: `channel_code`, `leads`, `won`, `win_rate_pct`, `revenue_inr`, `avg_deal_value_inr`,
   `cost_per_won_inr`, `cac_new_client_inr`, `sufficient_n`. Check: V7.
2. Conditional formatting for small n: select the table > Format > Cell elements > for **every number column** > Font color > Rules:
   `sufficient_n` is `false` > grey (#9AA5B1). Add a column header note: "grey = fewer than 10 leads, not comparable".
   Better: add a column from the measure `Sufficient n` evaluated per channel, so the table says "Insufficient n" in words.
3. Bar "Cost per won deal by source": values `Cost per Won Deal`, axis `dim_channel[channel_code]`. If no cost data, replace the chart by a text box
   "Acquisition effort not recorded: no cost per won deal can be shown".
4. Map: use `v_funnel_by_region`. Check the values first (query V8). The data has a `region` column, not a state column.
   - If the values are real states or countries, use a **Filled map**: Location = `region`, Tooltips = `leads`, `won`, `revenue_inr`.
   - If they are free text (for example "TVM", "Kerala", "unknown"), do not force a map. Use a bar chart by region and say "geography not recorded at state level".
   - Bing maps must be allowed: File > Options > Security > Map and filled map visuals (on). Without it the map stays blank.

## 8. Pages 4 and 5

**Page 4: Service Profitability** (check V9, V10)
1. Table from `v_service_profitability`: `service_code`, `projects`, `revenue_inr`, `gross_margin_pct`, `roi_pct`, `effective_hourly_rate_inr`,
   `profit_after_labour_inr`, `median_hours_error_pct`. Margin and ROI are blank for projects with no costs: show "no cost data", never 0.
2. Bar "Effective hourly rate by service" (`effective_hourly_rate_inr`), bar "Profit after labour".
3. Cards: `Gross Margin %`, `Median Hours Error %`.
4. Client concentration (Pareto): combo chart from `v_client_concentration`: columns `revenue_inr`, line `cum_share`, axis `client_key`
   (a client number, not a name; do not show names). Add a text line "Top client share = ..." from the first row.

**Page 5: Content and Experiment** (check V11, V12)
1. Bar from `v_content_performance` by `format`: `avg_save_share_rate`, `posts`. Grey out rows with `sufficient_n = false`.
2. Card `Save Share Rate`, card `Posts`.
3. Experiment table from `experiment_result` (V12): `exp_id`, `metric`, `arm`, `n`, `mean_value`, `ci_low`, `ci_high`, `effect_abs`, `underpowered`, `decision_note`.
   If the query returns no rows (EXP-001 not run yet), the page must say "EXP-001 has not been run: no result to show". Do not mock one up.
4. Forest plot (only when rows exist): there is no built-in forest chart. Use a **Clustered bar** or **Line and clustered** with `effect_abs` as the value
   and error bars (Format > Error bars > Upper = `ci_high`, Lower = `ci_low`). Always show `decision_note` as text beside it.

## 9. Bookmarks, tooltip page

1. **Bookmarks:** View > Bookmarks pane. Select page 1 with no filters > Add > name `Exec all time`. Set a date slicer to the last 3 months > Add > `Exec last 3 months`.
   Insert > **Buttons > Navigator > Page navigator** on every page for the 5 pages.
2. **KPI tooltip page** (the "KPI insight sheet", see `docs/kpi_insight_sheet.md`): add a page `Tooltip KPI`; Format page > Page information > **Allow use as tooltip** = on;
   Canvas settings Type = Tooltip. Put a card with `[Leads]` and a text box with the definition from `docs/kpi_dictionary.md`. On a visual on page 1:
   Format > General > Tooltips > Type = Report page > Page = `Tooltip KPI`.

## 10. Verify the report (R-08 step)

1. Print what the cards should show (writes `dashboard/powerbi_auxen/expected_values.csv`, which is aggregates only):

   ```powershell
   python -m auxen_growth.report.powerbi_checks expected
   ```
2. In Power BI, with **no slicer selected on any page**, add a hidden page `Export`. Model view > **New table** > paste the block from `export_cards.dax` >
   Enter. Put a Table visual on the Export page with the columns `kpi` and `value` > the "..." menu > **Export data** > CSV. Save it as
   `dashboard\powerbi_auxen\pbi_card_values.csv`. (The file is aggregates only. Do not commit it if it ever contains more than the 10 KPIs.)
3. Compare:

   ```powershell
   python -m auxen_growth.report.powerbi_checks compare dashboard\powerbi_auxen\pbi_card_values.csv
   ```
   Expected: every row `OK` and `10 of 10 match`. A `DIFF` means the DAX or a relationship differs from SQL: fix the report, never the check.
   Rows with no data in both places say `OK (no data in either)`.
4. For the visuals that are not cards (tables, bars), compare 2 or 3 values by eye against the matching `verification.sql` query.
5. Refresh test: add one row to a source CSV, run the pipeline, press **Home > Refresh** in Power BI, confirm the cards move to the new SQL numbers.

## 11. Troubleshooting

| Problem | Fix |
|---|---|
| "Unable to connect" | Is Docker running? `docker compose ps`. Port 5432 free? Try server `127.0.0.1`. |
| Cards show different numbers from SQL | A slicer is active, or a relationship is the wrong direction/inactive. Clear slicers, check Model view. |
| `Median Days to Close` blank | No won lead has `days_to_close`. Check V1/SQL; then it is correct to be blank. |
| Month names in the wrong order | Sort `month_name` by `month_number` (section 2, step 4). |
| `Leads Prior Month` blank for the first month | Correct: there is no month before it. |
| Map blank | Section 7, last bullet. |
| Slow refresh | Remove unused tables; the Auxen data is tiny, so a slow refresh is the connection, not the data. |

## 12. What you may claim

- OK: "Built a 5-page Power BI report on a PostgreSQL star schema, with DAX measures, a KPI tree, drill-through, bookmarks and a tooltip page; numbers reconciled to SQL."
- Only after you did it yourself, with your own numbers: the figures on the pages.
- Not OK: any claim of forecasting on this report, "statistically significant", a ranking of sources that have fewer than 10 leads, or anything about
  the EXP-001 result before it has been run.
- "Reconciled to SQL" is true only after step 10 shows all `OK`.
