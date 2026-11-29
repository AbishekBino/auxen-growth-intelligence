# Performance report (retail data)

Generated 29 Nov 2026 15:07 by `scripts/perf_benchmark.py`. PostgreSQL 16.16 (Debian 16.16-1.pgdg13+1). Table `mart.fact_sales_line`: 1,021,579 lines, 5,876 customers.
Each case ran once to warm up (not counted), then 5 times; the table shows the **median** time in milliseconds (ms). Times are for a warm cache on this computer, so they are not general benchmarks.

## How to read this

- **Seq Scan** means the database read the whole table. **Index Scan / Bitmap Index Scan** means it used an index (like the index at the back of a book) to jump to the few rows it needed.
- An index helps when a query needs a **small part** of a table. It usually does not help a query that must read **most** of the table, so a case showing no change is a normal and honest result.
- Primary keys always exist, so joins to the small dimension tables are fast in both phases.

## Before and after the retail indexes

| Case | Before (ms) | After (ms) | Change | Plan before | Plan after |
|---|---|---|---|---|---|
| P1 Cohort retention | 357.4 | 348.6 | no meaningful change | Aggregate, Hash Join, Seq Scan, Hash | Aggregate, Hash Join, Seq Scan, Hash |
| P2 Customer Pareto | 122.2 | 113.8 | no meaningful change | Subquery Scan, WindowAgg, Sort, Aggregate | Subquery Scan, WindowAgg, Sort, Aggregate |
| P3 Monthly revenue (plain view) | 2,051.2 | 2,028.2 | no meaningful change | Subquery Scan, WindowAgg, Aggregate, Gather | Subquery Scan, WindowAgg, Aggregate, Gather |
| L1 One customer's order lines | 36.9 | 0.158 | 233.6x faster | Gather Merge, Sort, Seq Scan | Sort, Bitmap Heap Scan, Bitmap Index Scan |
| L2 One month of sales by product | 46.2 | 10.4 | 4.4x faster | Aggregate, Gather, Seq Scan | Aggregate, Bitmap Heap Scan, Bitmap Index Scan |
| L3 One invoice | 41.0 | 0.017 | over 1,000x faster | Gather, Seq Scan | Bitmap Heap Scan, Bitmap Index Scan |

Indexes used after creation: P1: none; P2: none; P3: ix_sales_date; L1: ix_sales_customer; L2: ix_sales_date; L3: ix_sales_invoice

## What this run shows

- Faster with indexes: L1, L2, L3.
- No meaningful change: P1, P2, P3.

## Plain view versus materialised view (monthly revenue)

| Version | Median (ms) | Plan |
|---|---|---|
| Plain view `mart.v_retail_monthly_revenue` | 2,029.9 | Subquery Scan, WindowAgg, Aggregate, Gather |
| Materialised view `mart.mv_retail_monthly_revenue` | 0.008 | Seq Scan |

Change: over 1,000x faster. Refreshing the stored copy took 1,853.1 ms (the price paid once per build). The stored copy is only as fresh as the last `build-marts` run.

## Plans in detail

### P1 Cohort retention

reads every sale line, then counts customers per cohort and month.

Before (no retail indexes):
```
GroupAggregate  (cost=255987.89..302580.83 rows=776549 width=56) (actual time=322.065..325.463 rows=325 loops=1)
  Group Key: fo.cohort_month, ((((((EXTRACT(year FROM o.order_month) * '12'::numeric) + EXTRACT(month FROM o.order_month)) - (EXTRACT(year FROM fo.cohort_month) * '12'::numeric)) - EXTRACT(month FROM fo.cohort_month)))::integer), s.cohort_size
  Buffers: shared hit=10638
  CTE orders
    ->  HashAggregate  (cost=66754.98..80587.26 rows=776549 width=8) (actual time=279.588..282.148 rows=25507 loops=1)
          Group Key: f.customer_key, d.month_start
          Planned Partitions: 16  Batches: 1  Memory Usage: 4113kB
          Buffers: shared hit=10638
          ->  Hash Join  (cost=258.79..23074.10 rows=776549 width=8) (actual time=15.665..180.153 rows=776840 loops=1)
                Hash Cond: (f.date_key = d.date_key)
                Buffers: shared hit=10638
                ->  Seq Scan on fact_sales_line f  (cost=0.00..20775.79 rows=776549 width=8) (actual time=14.420..91.642 rows=776840 loops=1)
                      Filter: ((NOT is_return) AND (customer_key IS NOT NULL))
                      Rows Removed by Filter: 244739
                      Buffers: shared hit=10560
                ->  Hash  (cost=158.35..158.35 rows=8035 width=8) (actual time=1.225..1.226 rows=8035 loops=1)
                      Buckets: 8192  Batches: 1  Memory Usage: 378kB
                      Buffers: shared hit=78
                      ->  Seq Scan on dim_date d  (cost=0.00..158.35 rows=8035 width=8) (actual time=0.013..0.555 rows=8035 loops=1)
                            Buffers: shared hit=78
  CTE first_order
    ->  HashAggregate  (cost=19413.73..19415.73 rows=200 width=8) (actual time=9.141..9.564 rows=5853 loops=1)
          Group Key: orders.customer_key
          Batches: 1  Memory Usage: 737kB
          ->  CTE Scan on orders  (cost=0.00..15530.98 rows=776549 width=8) (actual time=0.000..5.861 rows=25507 loops=1)
  ->  Sort  (cost=155984.90..157926.28 rows=776549 width=20) (actual time=321.916..323.060 rows=25507 loops=1)
        Sort Key: fo.cohort_month, ((((((EXTRACT(year FROM o.order_month) * '12'::numeric) + EXTRACT(month FROM o.order_month)) - (EXTRACT(year FROM fo.cohort_month) * '12'::numeric)) - EXTRACT(month FROM fo.cohort_month)))::integer), s.cohort_size, o.customer_key
        Sort Method: quicksort  Memory: 1964kB
        Buffers: shared hit=10638
        ->  Hash Join  (cost=18.54..64083.83 rows=776549 width=20) (actual time=292.026..310.732 rows=25507 loops=1)
...
```

After (with indexes):
```
GroupAggregate  (cost=256941.48..303719.16 rows=779628 width=56) (actual time=325.775..329.443 rows=325 loops=1)
  Group Key: fo.cohort_month, ((((((EXTRACT(year FROM o.order_month) * '12'::numeric) + EXTRACT(month FROM o.order_month)) - (EXTRACT(year FROM fo.cohort_month) * '12'::numeric)) - EXTRACT(month FROM fo.cohort_month)))::integer), s.cohort_size
  Buffers: shared hit=10638
  CTE orders
    ->  HashAggregate  (cost=66936.26..80823.38 rows=779628 width=8) (actual time=279.538..281.983 rows=25507 loops=1)
          Group Key: f.customer_key, d.month_start
          Planned Partitions: 16  Batches: 1  Memory Usage: 4113kB
          Buffers: shared hit=10638
          ->  Hash Join  (cost=258.79..23082.18 rows=779628 width=8) (actual time=15.736..181.212 rows=776840 loops=1)
                Hash Cond: (f.date_key = d.date_key)
                Buffers: shared hit=10638
                ->  Seq Scan on fact_sales_line f  (cost=0.00..20775.79 rows=779628 width=8) (actual time=14.457..92.649 rows=776840 loops=1)
                      Filter: ((NOT is_return) AND (customer_key IS NOT NULL))
                      Rows Removed by Filter: 244739
                      Buffers: shared hit=10560
                ->  Hash  (cost=158.35..158.35 rows=8035 width=8) (actual time=1.254..1.255 rows=8035 loops=1)
                      Buckets: 8192  Batches: 1  Memory Usage: 378kB
                      Buffers: shared hit=78
                      ->  Seq Scan on dim_date d  (cost=0.00..158.35 rows=8035 width=8) (actual time=0.015..0.577 rows=8035 loops=1)
                            Buffers: shared hit=78
  CTE first_order
    ->  HashAggregate  (cost=19490.70..19492.70 rows=200 width=8) (actual time=10.013..10.518 rows=5853 loops=1)
          Group Key: orders.customer_key
          Batches: 1  Memory Usage: 737kB
          ->  CTE Scan on orders  (cost=0.00..15592.56 rows=779628 width=8) (actual time=0.000..6.443 rows=25507 loops=1)
  ->  Sort  (cost=156625.40..158574.47 rows=779628 width=20) (actual time=325.597..327.018 rows=25507 loops=1)
        Sort Key: fo.cohort_month, ((((((EXTRACT(year FROM o.order_month) * '12'::numeric) + EXTRACT(month FROM o.order_month)) - (EXTRACT(year FROM fo.cohort_month) * '12'::numeric)) - EXTRACT(month FROM fo.cohort_month)))::integer), s.cohort_size, o.customer_key
        Sort Method: quicksort  Memory: 1964kB
        Buffers: shared hit=10638
        ->  Hash Join  (cost=18.54..64337.85 rows=779628 width=20) (actual time=293.268..311.909 rows=25507 loops=1)
...
```

### P2 Customer Pareto

adds up revenue per customer, then ranks all customers.

Before (no retail indexes):
```
Subquery Scan on x  (cost=18732.36..19013.22 rows=4321 width=132) (actual time=106.422..110.629 rows=5853 loops=1)
  Buffers: shared hit=10560
  ->  WindowAgg  (cost=18732.36..18894.39 rows=4321 width=116) (actual time=106.418..107.569 rows=5853 loops=1)
        Buffers: shared hit=10560
        ->  WindowAgg  (cost=18732.36..18829.58 rows=4321 width=76) (actual time=102.295..105.342 rows=5853 loops=1)
              Buffers: shared hit=10560
              ->  Sort  (cost=18732.36..18743.16 rows=4321 width=36) (actual time=102.285..102.711 rows=5853 loops=1)
                    Sort Key: (sum(fact_sales_line.line_amount)) DESC, fact_sales_line.customer_key
                    Sort Method: quicksort  Memory: 421kB
                    Buffers: shared hit=10560
                    ->  Finalize HashAggregate  (cost=18417.42..18471.43 rows=4321 width=36) (actual time=99.686..101.184 rows=5853 loops=1)
                          Group Key: fact_sales_line.customer_key
                          Batches: 1  Memory Usage: 2769kB
                          Buffers: shared hit=10560
                          ->  Gather  (cost=17434.39..18352.60 rows=8642 width=36) (actual time=90.578..93.854 rows=17010 loops=1)
                                Workers Planned: 2
                                Workers Launched: 2
                                Buffers: shared hit=10560
                                ->  Partial HashAggregate  (cost=16434.39..16488.40 rows=4321 width=36) (actual time=76.911..78.430 rows=5670 loops=3)
                                      Group Key: fact_sales_line.customer_key
                                      Batches: 1  Memory Usage: 2513kB
                                      Buffers: shared hit=10560
                                      Worker 0:  Batches: 1  Memory Usage: 2513kB
                                      Worker 1:  Batches: 1  Memory Usage: 2513kB
                                      ->  Parallel Seq Scan on fact_sales_line  (cost=0.00..14816.58 rows=323562 width=10) (actual time=0.011..33.207 rows=258947 loops=3)
                                            Filter: ((NOT is_return) AND (customer_key IS NOT NULL))
                                            Rows Removed by Filter: 81580
                                            Buffers: shared hit=10560
Planning Time: 0.146 ms
Execution Time: 110.879 ms
```

After (with indexes):
```
Subquery Scan on x  (cost=18731.08..19010.32 rows=4296 width=132) (actual time=106.928..110.743 rows=5853 loops=1)
  Buffers: shared hit=10560
  ->  WindowAgg  (cost=18731.08..18892.18 rows=4296 width=116) (actual time=106.924..107.698 rows=5853 loops=1)
        Buffers: shared hit=10560
        ->  WindowAgg  (cost=18731.08..18827.74 rows=4296 width=76) (actual time=102.795..105.807 rows=5853 loops=1)
              Buffers: shared hit=10560
              ->  Sort  (cost=18731.08..18741.82 rows=4296 width=36) (actual time=102.783..103.226 rows=5853 loops=1)
                    Sort Key: (sum(fact_sales_line.line_amount)) DESC, fact_sales_line.customer_key
                    Sort Method: quicksort  Memory: 421kB
                    Buffers: shared hit=10560
                    ->  Finalize HashAggregate  (cost=18418.14..18471.84 rows=4296 width=36) (actual time=100.246..101.683 rows=5853 loops=1)
                          Group Key: fact_sales_line.customer_key
                          Batches: 1  Memory Usage: 2769kB
                          Buffers: shared hit=10560
                          ->  Gather  (cost=17440.80..18353.70 rows=8592 width=36) (actual time=91.258..94.412 rows=17028 loops=1)
                                Workers Planned: 2
                                Workers Launched: 2
                                Buffers: shared hit=10560
                                ->  Partial HashAggregate  (cost=16440.80..16494.50 rows=4296 width=36) (actual time=77.823..79.365 rows=5676 loops=3)
                                      Group Key: fact_sales_line.customer_key
                                      Batches: 1  Memory Usage: 2513kB
                                      Buffers: shared hit=10560
                                      Worker 0:  Batches: 1  Memory Usage: 2513kB
                                      Worker 1:  Batches: 1  Memory Usage: 2513kB
                                      ->  Parallel Seq Scan on fact_sales_line  (cost=0.00..14816.58 rows=324845 width=10) (actual time=0.012..34.046 rows=258947 loops=3)
                                            Filter: ((NOT is_return) AND (customer_key IS NOT NULL))
                                            Rows Removed by Filter: 81580
                                            Buffers: shared hit=10560
Planning Time: 0.207 ms
Execution Time: 111.024 ms
```

### P3 Monthly revenue (plain view)

groups every sale line by calendar month.

Before (no retail indexes):
```
Subquery Scan on v_retail_monthly_revenue  (cost=181567.98..181690.08 rows=1320 width=181) (actual time=2012.206..2012.366 rows=25 loops=1)
  Buffers: shared hit=21588, temp read=8216 written=8234
  ->  WindowAgg  (cost=181567.98..181676.88 rows=1320 width=189) (actual time=2012.204..2012.362 rows=25 loops=1)
        Buffers: shared hit=21588, temp read=8216 written=8234
        CTE bounds
          ->  Finalize Aggregate  (cost=19321.82..19321.84 rows=1 width=12) (actual time=111.883..112.000 rows=1 loops=1)
                Buffers: shared hit=10950
                ->  Gather  (cost=19321.60..19321.81 rows=2 width=8) (actual time=111.626..111.975 rows=3 loops=1)
                      Workers Planned: 2
                      Workers Launched: 2
                      Buffers: shared hit=10950
                      ->  Partial Aggregate  (cost=18321.60..18321.61 rows=1 width=8) (actual time=97.084..97.087 rows=1 loops=3)
                            Buffers: shared hit=10950
                            ->  Hash Join  (cost=258.79..16193.31 rows=425658 width=4) (actual time=12.922..81.229 rows=340526 loops=3)
                                  Hash Cond: (f_1.date_key = d_1.date_key)
                                  Buffers: shared hit=10950
                                  ->  Parallel Seq Scan on fact_sales_line f_1  (cost=0.00..14816.58 rows=425658 width=4) (actual time=0.011..20.612 rows=340526 loops=3)
                                        Buffers: shared hit=10560
                                  ->  Hash  (cost=158.35..158.35 rows=8035 width=8) (actual time=12.779..12.780 rows=8035 loops=3)
                                        Buckets: 8192  Batches: 1  Memory Usage: 378kB
                                        Buffers: shared hit=234
                                        ->  Seq Scan on dim_date d_1  (cost=0.00..158.35 rows=8035 width=8) (actual time=11.311..11.812 rows=8035 loops=3)
                                              Buffers: shared hit=234
        InitPlan 2 (returns $2)
          ->  CTE Scan on bounds bounds_1  (cost=0.00..0.02 rows=1 width=4) (actual time=0.004..0.004 rows=1 loops=1)
        ->  Sort  (cost=162246.12..162249.42 rows=1320 width=132) (actual time=2012.186..2012.191 rows=25 loops=1)
              Sort Key: ((g.m)::date)
              Sort Method: quicksort  Memory: 27kB
              Buffers: shared hit=21588, temp read=8216 written=8234
              ->  WindowAgg  (cost=162138.10..162177.70 rows=1320 width=132) (actual time=2012.162..2012.183 rows=25 loops=1)
...
```

After (with indexes):
```
Subquery Scan on v_retail_monthly_revenue  (cost=179824.22..179946.32 rows=1320 width=181) (actual time=2003.534..2003.707 rows=25 loops=1)
  Buffers: shared hit=11883, temp read=8216 written=8234
  ->  WindowAgg  (cost=179824.22..179933.12 rows=1320 width=189) (actual time=2003.532..2003.702 rows=25 loops=1)
        Buffers: shared hit=11883, temp read=8216 written=8234
        CTE bounds
          ->  Finalize Aggregate  (cost=17578.06..17578.09 rows=1 width=12) (actual time=99.200..99.329 rows=1 loops=1)
                Buffers: shared hit=1245
                ->  Gather  (cost=17577.84..17578.05 rows=2 width=8) (actual time=98.877..99.308 rows=3 loops=1)
                      Workers Planned: 2
                      Workers Launched: 2
                      Buffers: shared hit=1245
                      ->  Partial Aggregate  (cost=16577.84..16577.85 rows=1 width=8) (actual time=84.581..84.584 rows=1 loops=3)
                            Buffers: shared hit=1245
                            ->  Hash Join  (cost=259.21..14449.55 rows=425658 width=4) (actual time=11.627..69.232 rows=340526 loops=3)
                                  Hash Cond: (f_1.date_key = d_1.date_key)
                                  Buffers: shared hit=1245
                                  ->  Parallel Index Only Scan using ix_sales_date on fact_sales_line f_1  (cost=0.42..13072.82 rows=425658 width=4) (actual time=0.056..19.573 rows=340526 loops=3)
                                        Heap Fetches: 0
                                        Buffers: shared hit=895
                                  ->  Hash  (cost=158.35..158.35 rows=8035 width=8) (actual time=11.445..11.446 rows=8035 loops=3)
                                        Buckets: 8192  Batches: 1  Memory Usage: 378kB
                                        Buffers: shared hit=234
                                        ->  Seq Scan on dim_date d_1  (cost=0.00..158.35 rows=8035 width=8) (actual time=9.921..10.425 rows=8035 loops=3)
                                              Buffers: shared hit=234
        InitPlan 2 (returns $2)
          ->  CTE Scan on bounds bounds_1  (cost=0.00..0.02 rows=1 width=4) (actual time=0.004..0.004 rows=1 loops=1)
        ->  Sort  (cost=162246.12..162249.42 rows=1320 width=132) (actual time=2003.512..2003.518 rows=25 loops=1)
              Sort Key: ((g.m)::date)
              Sort Method: quicksort  Memory: 27kB
              Buffers: shared hit=11883, temp read=8216 written=8234
...
```

### L1 One customer's order lines

a lookup for a busy customer (top 10 percent by lines).

Before (no retail indexes):
```
Gather Merge  (cost=16882.52..16896.52 rows=120 width=25) (actual time=31.444..37.131 rows=314 loops=1)
  Workers Planned: 2
  Workers Launched: 2
  Buffers: shared hit=10672
  ->  Sort  (cost=15882.50..15882.65 rows=60 width=25) (actual time=18.277..18.285 rows=105 loops=3)
        Sort Key: date_key
        Sort Method: quicksort  Memory: 35kB
        Buffers: shared hit=10672
        Worker 0:  Sort Method: quicksort  Memory: 28kB
        Worker 1:  Sort Method: quicksort  Memory: 28kB
        ->  Parallel Seq Scan on fact_sales_line  (cost=0.00..15880.72 rows=60 width=25) (actual time=1.231..18.171 rows=105 loops=3)
              Filter: (customer_key = 502)
              Rows Removed by Filter: 340422
              Buffers: shared hit=10560
Planning Time: 0.057 ms
Execution Time: 37.160 ms
```

After (with indexes):
```
Sort  (cost=541.66..542.02 rows=146 width=25) (actual time=0.120..0.130 rows=314 loops=1)
  Sort Key: date_key
  Sort Method: quicksort  Memory: 42kB
  Buffers: shared hit=153
  ->  Bitmap Heap Scan on fact_sales_line  (cost=5.56..536.41 rows=146 width=25) (actual time=0.016..0.087 rows=314 loops=1)
        Recheck Cond: (customer_key = 502)
        Heap Blocks: exact=149
        Buffers: shared hit=153
        ->  Bitmap Index Scan on ix_sales_customer  (cost=0.00..5.52 rows=146 width=0) (actual time=0.009..0.009 rows=314 loops=1)
              Index Cond: (customer_key = 502)
              Buffers: shared hit=4
Planning Time: 0.046 ms
Execution Time: 0.148 ms
```

### L2 One month of sales by product

a date range that covers about one twenty-fourth of the data.

Before (no retail indexes):
```
Finalize HashAggregate  (cost=18852.64..18898.77 rows=3690 width=36) (actual time=42.605..45.845 rows=2791 loops=1)
  Group Key: product_key
  Batches: 1  Memory Usage: 1489kB
  Buffers: shared hit=10560
  ->  Gather  (cost=18013.17..18797.29 rows=7380 width=36) (actual time=38.487..42.762 rows=6604 loops=1)
        Workers Planned: 2
        Workers Launched: 2
        Buffers: shared hit=10560
        ->  Partial HashAggregate  (cost=17013.17..17059.29 rows=3690 width=36) (actual time=24.237..24.899 rows=2201 loops=3)
              Group Key: product_key
              Batches: 1  Memory Usage: 1233kB
              Buffers: shared hit=10560
              Worker 0:  Batches: 1  Memory Usage: 977kB
              Worker 1:  Batches: 1  Memory Usage: 977kB
              ->  Parallel Seq Scan on fact_sales_line  (cost=0.00..16944.87 rows=13660 width=10) (actual time=0.499..20.518 rows=13842 loops=3)
                    Filter: ((date_key >= 20101201) AND (date_key <= 20101231))
                    Rows Removed by Filter: 326684
                    Buffers: shared hit=10560
Planning Time: 0.085 ms
Execution Time: 45.982 ms
```

After (with indexes):
```
HashAggregate  (cost=11671.41..11717.90 rows=3719 width=36) (actual time=10.207..10.654 rows=2791 loops=1)
  Group Key: product_key
  Batches: 1  Memory Usage: 1489kB
  Buffers: shared hit=531
  ->  Bitmap Heap Scan on fact_sales_line  (cost=453.57..11506.95 rows=32892 width=10) (actual time=1.352..3.683 rows=41527 loops=1)
        Recheck Cond: ((date_key >= 20101201) AND (date_key <= 20101231))
        Heap Blocks: exact=492
        Buffers: shared hit=531
        ->  Bitmap Index Scan on ix_sales_date  (cost=0.00..445.35 rows=32892 width=0) (actual time=1.314..1.314 rows=41527 loops=1)
              Index Cond: ((date_key >= 20101201) AND (date_key <= 20101231))
              Buffers: shared hit=39
Planning Time: 0.092 ms
Execution Time: 10.764 ms
```

### L3 One invoice

a lookup of a single invoice number.

Before (no retail indexes):
```
Gather  (cost=1000.00..16884.82 rows=41 width=48) (actual time=31.415..41.090 rows=4 loops=1)
  Workers Planned: 2
  Workers Launched: 2
  Buffers: shared hit=10560
  ->  Parallel Seq Scan on fact_sales_line  (cost=0.00..15880.72 rows=17 width=48) (actual time=17.663..20.868 rows=1 loops=3)
        Filter: (invoice_no = '545187'::text)
        Rows Removed by Filter: 340525
        Buffers: shared hit=10560
Planning Time: 0.056 ms
Execution Time: 41.108 ms
```

After (with indexes):
```
Bitmap Heap Scan on fact_sales_line  (cost=4.74..161.59 rows=41 width=48) (actual time=0.006..0.008 rows=4 loops=1)
  Recheck Cond: (invoice_no = '545187'::text)
  Heap Blocks: exact=4
  Buffers: shared hit=7
  ->  Bitmap Index Scan on ix_sales_invoice  (cost=0.00..4.73 rows=41 width=0) (actual time=0.005..0.005 rows=4 loops=1)
        Index Cond: (invoice_no = '545187'::text)
        Buffers: shared hit=3
Planning Time: 0.027 ms
Execution Time: 0.014 ms
```

## A resume line you can defend (only if these numbers are still true when you apply)

Careful: indexes made none of the three analytical cases (P1 to P3) faster in this run. Do not write that indexes tuned the analytical queries unless the table above shows it.

Tuned analytical SQL on 1,021,579 retail lines; the best case (One invoice) went from 41.0 ms to 0.017 ms (over 1,000x faster) after adding indexes, and the monthly revenue query went from 2,029.9 ms to 0.008 ms with a materialised view.
