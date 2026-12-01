# SQL portfolio

44 documented queries in 10 files, written for PostgreSQL. Each query starts with its business question, why it matters, and the columns it returns, followed by two lines (interpretation and recommendation) that are written only after the query has been run on real data.

Run everything with `python -m auxen_growth.analytics.portfolio run`.

| Query | File | Business question | Track | Techniques |
|---|---|---|---|---|
| Q01 | `01_basic_filtering_aggregation.sql` | How many leads came from each source, and how many are won, lost or still open? | Auxen | GROUP BY, COUNT FILTER |
| Q02 | `01_basic_filtering_aggregation.sql` | How many leads arrive each month? | Auxen | date_trunc, GROUP BY |
| Q03 | `01_basic_filtering_aggregation.sql` | How much revenue does each service bring in? | Auxen | JOIN, SUM, AVG |
| Q04 | `01_basic_filtering_aggregation.sql` | Which 10 projects earned the most? | Auxen | ORDER BY, LIMIT |
| Q05 | `02_joins_and_relationships.sql` | How much revenue did each lead source produce, following the link from lead to project? | Auxen | JOIN across two tables, COUNT DISTINCT |
| Q06 | `02_joins_and_relationships.sql` | Which records point at something that does not exist, or are missing a partner record? | Auxen | anti-join (LEFT JOIN ... IS NULL), UNION ALL |
| Q07 | `02_joins_and_relationships.sql` | Which won leads never recorded a proposal? | Auxen | filtering, contradiction check |
| Q08 | `02_joins_and_relationships.sql` | What share of clients bought more than once? | Auxen | CTE, COUNT FILTER |
| Q09 | `03_funnel_conversion.sql` | How many leads reach each stage of the funnel? | Auxen | GROUP BY on a stage table, subquery |
| Q10 | `03_funnel_conversion.sql` | For each source: leads, qualified, proposals, won and win rate. | Auxen | COUNT FILTER, JOIN |
| Q11 | `03_funnel_conversion.sql` | Win rate by service and client type, counting only decided leads. | Auxen | two-column GROUP BY, COALESCE |
| Q12 | `03_funnel_conversion.sql` | How many leads drop out between one funnel stage and the next? | Auxen | CTE, LAG |
| Q13 | `03_funnel_conversion.sql` | What is the win rate counting all leads, and counting only decided leads? | Auxen | COUNT FILTER, two denominators |
| Q14 | `04_cohort_retention.sql` | Of the leads created each month, how many were won within 30, 60 and 90 days? | Auxen | CTE, GREATEST, censoring guard |
| Q15 | `04_cohort_retention.sql` | Of the customers who first bought in a month, what share came back in each later month? | Retail | CTE, self-join, month arithmetic |
| Q16 | `04_cohort_retention.sql` | What share of retail customers ordered at least twice? | Retail | CTE, COUNT DISTINCT, COUNT FILTER |
| Q17 | `04_cohort_retention.sql` | How much of a cohort's first-month revenue does it still bring in later? | Retail | FIRST_VALUE window, cohort revenue |
| Q18 | `05_window_functions.sql` | Rank the lead sources by the revenue they brought in. | Auxen | RANK, DENSE_RANK, CTE |
| Q19 | `05_window_functions.sql` | What is the most recent lead of each client? | Auxen | ROW_NUMBER, PARTITION BY |
| Q20 | `05_window_functions.sql` | What is the running total of booked revenue, month by month? | Auxen | running SUM window |
| Q21 | `05_window_functions.sql` | What is the 3-month moving average of new leads? | Auxen | moving average (ROWS BETWEEN) |
| Q22 | `05_window_functions.sql` | How many more or fewer leads came this month than last month? | Auxen | LAG, month-over-month change |
| Q23 | `05_window_functions.sql` | Give every retail customer a recency, frequency and monetary score from 1 to 5. | Retail | NTILE, three scores in one query |
| Q24 | `05_window_functions.sql` | What is a typical project value: the mean, the median and the 90th percentile? | Auxen | percentile_cont (median and 90th percentile) |
| Q25 | `06_pareto_revenue_analysis.sql` | How much of Auxen's revenue comes from the biggest clients? | Auxen | running SUM window, ROW_NUMBER |
| Q26 | `06_pareto_revenue_analysis.sql` | Which retail customers make up the first 80 percent of revenue? | Retail | running SUM window, CASE classes |
| Q27 | `06_pareto_revenue_analysis.sql` | Which products make up classes A, B and C by revenue? | Retail | running SUM window, JOIN to a lookup table |
| Q28 | `06_pareto_revenue_analysis.sql` | What share of total Auxen revenue does each service bring? | Auxen | window over an aggregate: SUM(SUM()) |
| Q29 | `07_month_over_month_growth.sql` | How did retail net revenue change from month to month? | Retail | CTE, LAG, month-over-month percent |
| Q30 | `07_month_over_month_growth.sql` | How does each month compare with the same month a year earlier? | Retail | self-join on the same month a year earlier |
| Q31 | `07_month_over_month_growth.sql` | What is the year-to-date retail revenue at the end of each month? | Retail | running SUM with PARTITION BY year |
| Q32 | `07_month_over_month_growth.sql` | How did Auxen's booked revenue change from month to month? | Auxen | CTE, LAG |
| Q33 | `08_data_quality_queries.sql` | Are there leads that look like duplicates (same date, source, service and client)? | Auxen | GROUP BY ... HAVING, string_agg |
| Q34 | `08_data_quality_queries.sql` | Which records have dates in an impossible order? | Auxen | UNION ALL of date-logic checks |
| Q35 | `08_data_quality_queries.sql` | How many values are missing in each column of the leads table? | Auxen | jsonb_each_text, a null profile of every column |
| Q36 | `08_data_quality_queries.sql` | How many retail lines are cancellations, have negative quantities or no customer, split by line class? | Retail | COUNT FILTER by line class |
| Q37 | `08_data_quality_queries.sql` | Do the totals in the raw tables still match the totals in the warehouse? | Both | scalar subqueries, UNION ALL, reconciliation |
| Q38 | `09_business_case_queries.sql` | What does each source cost per won deal and per new client? | Auxen | CTE, ROW_NUMBER for first win, NULLIF |
| Q39 | `09_business_case_queries.sql` | Which services earn the best margin and hourly rate? | Auxen | COUNT FILTER, ratios over projects with known costs |
| Q40 | `09_business_case_queries.sql` | How long does it take to close a won deal, by source (median)? | Auxen | percentile_cont on won leads |
| Q41 | `10_interview_practice_queries.sql` | Which source has the second-highest revenue? (No LIMIT, no window function.) | Auxen | nested subqueries without LIMIT |
| Q42 | `10_interview_practice_queries.sql` | In which stretches did monthly leads grow month after month? | Auxen | gaps and islands: LAG plus a running SUM of break flags |
| Q43 | `10_interview_practice_queries.sql` | Which retail customers bought in each of the last three months of the data? | Retail | DISTINCT, HAVING COUNT = n |
| Q44 | `10_interview_practice_queries.sql` | Is the average order value the same as the typical order value? | Retail | AVG versus percentile_cont |

## Ports to other databases

Queries Q10, Q18, Q22, Q26, Q29 are translated in `mysql/` and `sqlserver/`.

| Dialect | Status |
|---|---|
| MySQL 8 | Executed in the Docker `ports` profile; results compared with PostgreSQL (`python scripts/run_mysql_ports.py`) |
| SQL Server | Syntax-ported, not executed (no SQL Server container was run) |

Main differences: `date_trunc` becomes `DATE_SUB(...)` (MySQL) or `DATEFROMPARTS` (SQL Server); `COUNT(*) FILTER (WHERE ...)` becomes `SUM(CASE WHEN ... THEN 1 ELSE 0 END)`; `x::numeric` becomes `CAST(x AS DECIMAL)`; and PostgreSQL schema names (`mart.fact_lead`) are dropped in MySQL.
