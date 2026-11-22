-- Retail dimensions, built from staging.stg_retail_lines (sale and return lines only).
-- Keys are numbered in code order, so a rebuild gives the same keys.

DROP TABLE IF EXISTS mart.dim_country CASCADE;
CREATE TABLE mart.dim_country AS
SELECT (ROW_NUMBER() OVER (ORDER BY country_name))::int AS country_key, country_name
FROM (
  SELECT DISTINCT COALESCE(country, 'Unknown') AS country_name
  FROM staging.stg_retail_lines WHERE line_class IN ('sale', 'return')
) t;
ALTER TABLE mart.dim_country ADD PRIMARY KEY (country_key);
ALTER TABLE mart.dim_country ADD UNIQUE (country_name);

DROP TABLE IF EXISTS mart.dim_customer CASCADE;
CREATE TABLE mart.dim_customer AS
WITH lines AS (
  SELECT customer_id, COALESCE(country, 'Unknown') AS country, invoice_ts, line_class
  FROM staging.stg_retail_lines
  WHERE line_class IN ('sale', 'return') AND customer_id IS NOT NULL
),
firsts AS (   -- first order = first SALE line; a customer with only returns has no first order date
  SELECT customer_id, MIN(invoice_ts::date) FILTER (WHERE line_class = 'sale') AS first_order_date
  FROM lines GROUP BY customer_id
),
countries AS (   -- primary country = the country on most lines (ties: alphabetical)
  SELECT customer_id, country FROM (
    SELECT customer_id, country,
           ROW_NUMBER() OVER (PARTITION BY customer_id ORDER BY COUNT(*) DESC, country) AS rk
    FROM lines GROUP BY customer_id, country
  ) x WHERE rk = 1
)
SELECT (ROW_NUMBER() OVER (ORDER BY f.customer_id))::int AS customer_key,
       f.customer_id, f.first_order_date, c.country AS primary_country
FROM firsts f JOIN countries c USING (customer_id);
ALTER TABLE mart.dim_customer ADD PRIMARY KEY (customer_key);
ALTER TABLE mart.dim_customer ADD UNIQUE (customer_id);

DROP TABLE IF EXISTS mart.dim_product CASCADE;
CREATE TABLE mart.dim_product AS
WITH lines AS (
  SELECT stock_code, description FROM staging.stg_retail_lines WHERE line_class IN ('sale', 'return')
),
codes AS (SELECT DISTINCT stock_code FROM lines),
ranked AS (   -- canonical description = the most frequent one (ties: alphabetical)
  SELECT stock_code, description,
         ROW_NUMBER() OVER (PARTITION BY stock_code ORDER BY COUNT(*) DESC, description) AS rk
  FROM lines WHERE description IS NOT NULL GROUP BY stock_code, description
)
SELECT (ROW_NUMBER() OVER (ORDER BY c.stock_code))::int AS product_key,
       c.stock_code, r.description AS canonical_description
FROM codes c LEFT JOIN ranked r ON r.stock_code = c.stock_code AND r.rk = 1;
ALTER TABLE mart.dim_product ADD PRIMARY KEY (product_key);
ALTER TABLE mart.dim_product ADD UNIQUE (stock_code);