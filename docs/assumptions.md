# Assumptions and decisions log

Every number in this project rests on the choices below. If you change one, add a row to the change log at the bottom.

## Fixed by the project design
- Auxen money is in INR. Times are `Asia/Kolkata`. The financial year runs April to March.
- Retail data (UCI Online Retail II) is in GBP and uses calendar months. It is never mixed with Auxen numbers.
- Funnel stages: `lead` then `qualified` then `proposal` then `won`. The other end state is `lost`.
- Booked revenue (time series) is grouped by project `start_date`. Cohort revenue (funnel) is grouped by lead `created_date`. Every chart says which one it uses.
- Internal hourly rate is 500 INR (`INTERNAL_HOURLY_RATE_INR` in `.env`). It is an assumption and is shown in every cost footnote.

## Small-n gates (rules of thumb, editable in `config/gates.yaml`)
A module shows "insufficient data" instead of numbers when its gate fails.

| Gate | Value | Meaning |
|---|---|---|
| comparison_min_n | 10 | rows needed in each group before comparing groups |
| alert_min_n | 10 | rows needed before a KPI alert can fire |
| rfm_min_clients | 100 | clients needed for RFM segments |
| ltv_min_clients | 30 | clients needed for lifetime value |
| forecast_min_months | 24 | complete months needed to forecast |
| yoy_min_months | 13 | months needed for year-on-year |
| ml_min_leads | 200 | leads needed for a model |
| ml_min_wins | 40 | won leads needed for a model |

## My own choices (not in the design, so check them)
- `config/channels.yaml` groups the 10 lead sources into 7 groups (social_organic, direct_message, referral, marketplace, outbound, web, other) and `config/services.yaml` groups the 7 services into 4 families (engineering, design, data_ai, other). Both are judgement calls and easy to change.

## Warehouse choices (Stage 6, mine, so check them)
- Every build-marts run rebuilds all mart tables from scratch. Keys are numbered in code order, so the same data gives the same keys.
- A project whose service text is not one of the 7 service words (for example `Instagram Handling`) is counted under service `other`; the original text is kept in `fact_project.service_type`.
- Unknown costs stay unknown: no cost row, or an all-empty cost row, gives NULL profit, never zero cost.
- `acquisition_cost_proxy_inr` = effort hours x hourly rate + ad spend. Missing hours count as 0, and `effort_hours_recorded` says whether they were filled in.
- Post rates are fractions of reach: `save_share_rate` = (saves + shares) / reach, `like_rate` = likes / reach, `comment_rate` = comments / reach. The blueprint names these metrics but gives no formulas.
- `effective_hourly_rate_inr` = revenue / actual hours. `hours_error_pct` = (actual - estimated) / estimated x 100.
- `dim_client.first_won_date` = the first won lead's outcome date, or the first project start if the client has no lead. `is_repeat` means 2 or more projects.
- Retail: the first order date is the first SALE line; a line with no country is shown as `Unknown`; only classes sale and return reach the facts.
- `publish_datetime` is written as `YYYY-MM-DD HH:MM` in IST on a 24-hour clock.

## Retail data (verified 21 Nov 2026 on the UCI page)
- Licence CC BY 4.0: credit the author (Chen, D. 2012, https://doi.org/10.24432/C5CG6D) in the README and case study.
- UCI lists one file, `online_retail_II.xlsx` (43.5 MB), 1,067,371 lines, 1 Dec 2009 to 9 Dec 2011, GBP.
- Sheet layout is confirmed from your own load: see `docs/retail_profile.md`.

## Retail cleaning choices (mine, editable in `sql/03a_stg_retail_lines.sql`)
- Cancellation = invoice number starts with C (upper or lower case).
- A missing stock code or missing price counts as non-product or invalid price.
- Lines without a customer id stay in revenue and product analysis and leave customer analysis.
- Retail staging lives in `sql/03a_stg_retail_lines.sql` (rebuilt each load). Auxen staging views go in `sql/03_staging.sql` in Stage 6.

## Known data-quality findings (Stage 8)
- DQ-09 (warning): delivered projects have no actual_hours yet. Hours were not tracked; add them to auxen_projects.csv to enable hourly-rate and profit-after-labour figures.
- DQ-18 (warning): the newest lead is more than 14 days old. This simply measures how long ago the last lead was logged.
- R-05b (warning): there are won leads but no qualified or proposal dates in the data, so the funnel steps in between are empty. Fill qualified_date and proposal_sent_date to repair it.
- DQ-14 (note): no costs file yet, so project costs are unknown (shown as empty, never as zero).
- R-04b (note): two projects (P-0011, P-0012) have no lead. Their revenue counts in booked revenue but not in lead (cohort) revenue.

## Change log
| Date | What changed | Why |
|---|---|---|

## View definitions (Stage 7, mine, so check them)
- Stage conversion: entered_from = leads that reached the earlier stage; reached_to = those that ALSO reached the next stage.
- Cycle time (median days to qualify, propose, close) uses WON leads only.
- Channel scorecard: cost columns are empty when no acquisition cost was recorded at all. A new-client win is the first won lead of a client.
- Service profitability: revenue_inr covers all projects, but margin and ROI use only projects with recorded costs.
- Cohort win rate shows the 30, 60 or 90 day figure only when the whole cohort has had that long (month end plus N days has passed in the data).
- v_content_performance groups by post format. v_post_to_lead_link counts Instagram-sourced leads created in the 7 days from each post's publish date; windows overlap, and it shows association, not cause.
- Retail: AOV = gross sales / orders. v_retail_country_revenue is one row per country; v_retail_returns is one row per month. v_retail_monthly_revenue adds is_partial_month for a last month the data does not fully cover.
- KPI alerts use an as-of date taken from the data (latest lead, outcome or project date), never today's date. The view adds a compared_value column showing the number that was tested against the threshold.
- v_pipeline_health: rows_rejected_last_run counts rows rejected in the latest load of each Auxen file, so an unchanged re-run does not hide open problems. stale_data_days uses today's date on purpose.
## SQL portfolio (Stage 10)
- 44 queries in sql_portfolio/, PostgreSQL. Interpretation and recommendation lines are written by me only after running on my real data.
- Queries that group by month (Q21, Q22, Q29, Q42) only show months that have data. Empty months are not filled, unlike the dashboard views.
- MySQL ports (Q10, Q18, Q22, Q26, Q29) are executed and compared with PostgreSQL by scripts/run_mysql_ports.py. SQL Server ports are syntax-ported, not executed.

## Experiment and statistics (Stage 11)
- EXP-001 guardrail margin: B may be at most 10% (relative) below A on like rate and comment rate.
- Outcomes stay hidden until both arms have 12 complete posts, or 7 days after the last scheduled slot.
- Schedule: pairs share topic, time and CTA; a seeded coin flip sets which style goes first.
- Criteo v2.1 (checked 7 Dec 2026): 13,979,592 rows, 85% treated, CC BY-NC-SA 4.0 (non-commercial).

## RFM recency (Stage 12 note)
- Recency in `mart.retail_rfm` uses the customer's last date on ANY line, returns included. Frequency and money ignore returns. Kept as built; the pandas cross-check (`analytics/rfm.py`) copies this rule and matches the SQL on all 5,853 customers.

Pivot tables and charts were built in a spreadsheet app without slicers or Power Query. The monthly MIS was built in Power BI Desktop.

## Hosted dashboard

Tableau Public: [Auxen Growth Intelligence: Executive Dashboards]## Hosted dashboard

Tableau Public: [Auxen Growth Intelligence: Executive Dashboards]
https://public.tableau.com/app/profile/abishek.bino/viz/Auxen_Growth_Executive/AuxenGrowthExecutive