-- Shared dimensions. Rebuilt in full on every build-marts run (DROP ... CASCADE also drops views built on them;
-- the later files recreate those views in the same run).

DROP TABLE IF EXISTS mart.dim_date CASCADE;
CREATE TABLE mart.dim_date AS
SELECT
  to_char(d, 'YYYYMMDD')::int                           AS date_key,
  d::date                                               AS date_value,
  EXTRACT(YEAR FROM d)::int                             AS year,
  EXTRACT(QUARTER FROM d)::int                          AS quarter,
  EXTRACT(MONTH FROM d)::int                            AS month_number,
  to_char(d, 'FMMonth')                                 AS month_name,
  date_trunc('month', d)::date                          AS month_start,
  date_trunc('week', d)::date                           AS week_start,
  CASE WHEN EXTRACT(MONTH FROM d) >= 4
       THEN 'FY' || EXTRACT(YEAR FROM d)::int || '-' || right((EXTRACT(YEAR FROM d)::int + 1)::text, 2)
       ELSE 'FY' || (EXTRACT(YEAR FROM d)::int - 1) || '-' || right(EXTRACT(YEAR FROM d)::int::text, 2)
  END                                                   AS fiscal_year,
  EXTRACT(ISODOW FROM d) IN (6, 7)                      AS is_weekend
FROM generate_series(date '2009-01-01', date '2030-12-31', interval '1 day') AS g(d);
ALTER TABLE mart.dim_date ADD PRIMARY KEY (date_key);

-- One row: the numbers the model uses (copied from .env at build time, so every report can show them).
DROP TABLE IF EXISTS mart.model_params CASCADE;
CREATE TABLE mart.model_params (
  id int PRIMARY KEY DEFAULT 1 CHECK (id = 1),
  hourly_rate_inr numeric(10,2) NOT NULL
);

-- Created empty here; build-marts fills them from config/channels.yaml and config/services.yaml.
DROP TABLE IF EXISTS mart.dim_channel CASCADE;
CREATE TABLE mart.dim_channel (
  channel_key int PRIMARY KEY,
  channel_code text NOT NULL UNIQUE,
  channel_group text NOT NULL
);
DROP TABLE IF EXISTS mart.dim_service CASCADE;
CREATE TABLE mart.dim_service (
  service_key int PRIMARY KEY,
  service_code text NOT NULL UNIQUE,
  service_family text NOT NULL
);