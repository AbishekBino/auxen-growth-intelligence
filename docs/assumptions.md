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
- `config/channels.yaml` groups the 10 lead sources into 7 channel groups: social, messaging, referral, marketplace, website, outbound, other. This is a judgement call and is easy to change.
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

## Change log
| Date | What changed | Why |
|---|---|---|