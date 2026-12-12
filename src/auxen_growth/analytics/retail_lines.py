"""Shared helper for the retail cross-checks: read the sales lines once, as a pandas table."""
import pandas as pd
from sqlalchemy import text

from .. import db


def load_lines() -> pd.DataFrame:
    """One row per sale or return line: customer_key, product_key, invoice_no, is_return, line_amount, date_value."""
    sql = text("""SELECT f.customer_key, f.product_key, f.invoice_no, f.is_return,
                         f.line_amount::float AS line_amount, d.date_value, d.month_start
                  FROM mart.fact_sales_line f JOIN mart.dim_date d ON d.date_key = f.date_key""")
    with db.get_engine().connect() as conn:
        lines = pd.read_sql(sql, conn)
    lines["date_value"] = pd.to_datetime(lines["date_value"])
    lines["month_start"] = pd.to_datetime(lines["month_start"])
    return lines