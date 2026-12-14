# KPI dictionary

One definition per KPI, so a number means the same thing in SQL, Excel, Power BI, the reports and the deck.
The **Snapshot name** column is the exact `kpi` value stored in `mart.kpi_snapshot` (written by `python -m auxen_growth.pipeline snapshot`).
A dash means the KPI is shown in dashboards or views but is not part of the snapshot.

Basis note: **cohort basis** groups money by the date the lead was created (funnel view); **booked basis** groups it by project `start_date` (time-series view). Do not mix them.

## Auxen KPIs

| KPI | Definition | Snapshot name | Where it comes from |
|---|---|---|---|
| Leads | Rows in `fact_lead` | `leads` | `mart.fact_lead` |
| Qualified rate | Qualified / Leads | `qualified_rate_pct` | `mart.fact_lead` |
| Win rate | Won / Leads (recent cohorts are understated while leads are still open) | `win_rate_pct` | `mart.v_funnel_by_channel` |
| **Decided win rate** | Won / (Won + Lost) | `decided_win_rate_pct` | `mart.v_funnel_by_channel` |
| Close rate | Won / Proposals | - | `mart.v_stage_conversion` |
| Cohort revenue | Revenue of projects linked to leads created in the period (funnel basis) | `cohort_revenue_inr` | `mart.fact_lead.revenue_inr` |
| Booked revenue | Revenue by project `start_date` (time-series basis) | `booked_revenue_inr` | `mart.fact_project` |
| Avg deal value | Cohort revenue of won leads / Won | `avg_deal_value_inr` | `mart.v_channel_scorecard` |
| Revenue per lead | Cohort revenue / Leads | `revenue_per_lead_inr` | `mart.v_channel_scorecard` |
| **KPI tree** | Cohort revenue = Leads x Win rate x Avg deal value (exact on the cohort basis only) | - | `mart.v_channel_scorecard` |
| Cycle time | Median days from created to outcome, won leads only | `median_days_to_close` | `mart.v_cycle_time` |
| Effective hourly rate | Revenue / actual hours (projects with hours) | - | `mart.v_service_profitability` |
| Hours error % | (actual - estimated) / estimated | - | `mart.v_service_profitability` |
| Acquisition cost proxy | `hours x INTERNAL_HOURLY_RATE_INR + ad_spend` | - | `mart.fact_lead` |
| Cost per won deal | Proxy over all leads from a source / Won from that source | - | `mart.v_channel_scorecard` |
| **CAC (new client)** | Proxy of all leads in the period / new clients won in the period | - | `mart.v_channel_scorecard` |
| Cost per qualified lead | Proxy / Qualified leads | - | `mart.v_channel_scorecard` |
| Revenue-to-cost ratio | Cohort revenue / proxy (not ROAS) | - | `mart.v_channel_scorecard` |
| **Gross margin** | (Revenue - direct costs) / revenue, only projects with `costs_recorded` | `gross_margin_pct` | `mart.fact_project` |
| **ROI** | Gross profit / direct cost (empty when cost is 0) | - | `mart.v_service_profitability` |
| Profit after labour | Gross profit - `actual_hours x rate` | - | `mart.v_service_profitability` |
| Repeat client rate | Clients with 2+ projects / clients with a project | `repeat_client_rate_pct` | `mart.v_repeat_clients` |
| LTV, LTV:CAC | **GATED** (`ltv_min_clients`); until the gate passes the dashboards show "avg revenue per client to date" | - | `mart.v_repeat_clients` |
| Save-share rate | (Saves + Shares) / Reach, over posts with a reach and a saves or shares value | `save_share_rate_pct` | `mart.fact_post` |

## Retail KPIs (public UCI data, in GBP)

| KPI | Definition | Snapshot name | Where it comes from |
|---|---|---|---|
| Retail net revenue | `sale` lines minus `return` lines | `net_revenue_gbp` | `mart.v_retail_kpis` |
| Retail orders | Distinct non-return invoices | `orders` | `mart.v_retail_kpis` |
| Retail active customers | Distinct customers with a non-return line (guests excluded) | `active_customers` | `mart.v_retail_kpis` |
| Retail AOV | Gross sales / orders | `aov_gbp` | `mart.v_retail_kpis` |
| Return rate | Returned value / gross sales | `return_rate_pct` | `mart.v_retail_kpis` |
| Repeat purchase rate | Customers with 2+ orders / customers | - | retail cohort views |

## Rules that apply to every KPI

- **As-of date comes from the data**, never today's date.
- **Small-n gates** (`config/gates.yaml`): a comparison needs at least `comparison_min_n` rows per group and an alert at least `alert_min_n`. The `n` column in `mart.kpi_snapshot` is the number of rows behind each value; reports must check it.
- **Unknown is not zero.** A KPI that cannot be computed (no denominator) is stored as empty, not 0.
- Every cost visual carries the footnote: "Cost proxy uses an internal hourly rate of the INTERNAL_HOURLY_RATE_INR value (assumption D8)."
