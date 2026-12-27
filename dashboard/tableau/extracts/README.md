# Tableau extracts (aggregated only)

Made by `python -m auxen_growth.report.make_tableau_extracts`. Do not edit by hand: re-run the command.

Rules these files follow (checked by the same command, and by tests):
- Totals only. No lead, client, project, post, customer or invoice ids; no names, emails, phone numbers or free text.
- Auxen groups with fewer than 3 records are merged into "Other (small groups)". A revenue figure that rests on fewer than 3 deals is blank
  (`revenue_hidden_small_n` = True).
- A column called `sufficient_n` is False where there are fewer than the comparison gate (`comparison_min_n` in `config/gates.yaml`) decided
  records: grey those marks out and never rank them.

| File | One row per | Source view |
|---|---|---|
| auxen_kpis.csv | KPI | mart.fact_lead, mart.fact_project, mart.fact_post (same SQL as the KPI snapshot) |
| auxen_funnel.csv | funnel stage | mart.fact_lead |
| auxen_monthly_trend.csv | month a lead was created | mart.v_monthly_pipeline |
| auxen_revenue_by_service.csv | service group | mart.v_service_profitability |
| retail_kpis.csv | KPI | mart.v_retail_kpis |
| retail_monthly_revenue.csv | month | mart.v_retail_monthly_revenue |
| retail_country_revenue.csv | country | mart.v_retail_country_revenue |
| retail_rfm_segments.csv | RFM segment | mart.v_retail_rfm_segments |
| retail_cohort_retention.csv | cohort month and month index | mart.v_retail_cohort_retention |

Retail data: Online Retail II, Daqing Chen, UCI Machine Learning Repository, licence CC BY 4.0
(https://archive.ics.uci.edu/dataset/502/online+retail+ii). Money is GBP. The last month (December 2011) is partial.
Auxen money is INR.
