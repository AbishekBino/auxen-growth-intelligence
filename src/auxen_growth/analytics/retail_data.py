"""Reads the retail fact lines into pandas so the pandas cross-checks (rfm, cohort, pareto) can start from the same rows
as the SQL views, but do their own calculation. Money is read as whole units of 1/10,000 (a column of integers), because
the raw price has 4 decimals. Adding integers is exact, so SQL and pandas can be compared without rounding noise."""
from __future__ import annotations

import pandas as pd
from sqlalchemy import text

from .. import db


class RetailAnalyticsError(Exception):
    """The retail data is not ready. The message says what to run."""


SALES_SQL = """
SELECT f.customer_key, f.product_key, f.invoice_no, d.date_value AS order_date, f.is_return,
       ROUND(f.line_amount * 10000)::bigint AS amount_e4
FROM mart.fact_sales_line f
JOIN mart.dim_date d ON d.date_key = f.date_key
"""

MONTHLY_SQL = "SELECT month, net_revenue, is_partial_month FROM mart.v_retail_monthly_revenue ORDER BY month"


def require_object(engine, name: str, hint: str = "Load the retail file (ingest-retail) and run build-marts first.") -> None:
    with engine.connect() as conn:
        if not conn.execute(text("SELECT to_regclass(:n) IS NOT NULL"), {"n": name}).scalar():
            raise RetailAnalyticsError(f"{name} does not exist. {hint}")


def load_sales_lines(engine=None) -> pd.DataFrame:
    """One row per retail line (sales and returns). Columns: customer_key (may be empty), product_key, invoice_no,
    order_date, is_return, amount_e4 (line amount x 10,000, a whole number)."""
    engine = engine or db.get_engine()
    require_object(engine, "mart.fact_sales_line")
    with engine.connect() as conn:
        lines = pd.read_sql(text(SALES_SQL), conn)
    lines["customer_key"] = lines["customer_key"].astype("Int64")
    lines["order_date"] = pd.to_datetime(lines["order_date"])
    lines["is_return"] = lines["is_return"].astype(bool)
    lines["amount_e4"] = lines["amount_e4"].astype("int64")
    return lines


def load_monthly_revenue(engine=None) -> pd.DataFrame:
    """Monthly net revenue straight from the SQL view: month, net_revenue (float), is_partial_month."""
    engine = engine or db.get_engine()
    require_object(engine, "mart.v_retail_monthly_revenue")
    with engine.connect() as conn:
        monthly = pd.read_sql(text(MONTHLY_SQL), conn)
    monthly["month"] = pd.to_datetime(monthly["month"])
    monthly["net_revenue"] = monthly["net_revenue"].astype(float)
    monthly["is_partial_month"] = monthly["is_partial_month"].astype(bool)
    return monthly


def money(amount_e4) -> float:
    """Whole units of 1/10,000 to currency (display only)."""
    return amount_e4 / 10000
