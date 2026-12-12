"""Cohort retention in pandas, to cross-check mart.v_retail_cohort_retention.

Business question: of the customers who first bought in a month, how many bought again 1, 2, 3 ... months later?
Why it matters:    it shows whether customers come back, which matters more than a one-off sale.
How to read it:    month_index 0 is the first-order month (always 100%). Later months show the share still buying.
                   Small cohorts are noisy: read cohort_size before reading the percentage.

    python -m auxen_growth.analytics.cohort    print the comparison on the loaded retail data
"""
import sys
import numpy as np
import pandas as pd
from sqlalchemy import text

from .. import db
from .retail_lines import load_lines


def compute_cohorts(lines: pd.DataFrame) -> pd.DataFrame:
    orders = (lines[(~lines["is_return"]) & lines["customer_key"].notna()][["customer_key", "month_start"]]
              .drop_duplicates())
    first = orders.groupby("customer_key")["month_start"].min().rename("cohort_month")
    orders = orders.join(first, on="customer_key")
    orders["month_index"] = ((orders["month_start"].dt.year - orders["cohort_month"].dt.year) * 12
                             + orders["month_start"].dt.month - orders["cohort_month"].dt.month)
    sizes = first.value_counts().rename("cohort_size")
    out = (orders.groupby(["cohort_month", "month_index"])["customer_key"].nunique()
           .rename("active_customers").reset_index().join(sizes, on="cohort_month"))
        # Round half UP to one decimal, like SQL ROUND (Python's round() would turn 6.25 into 6.2, SQL gives 6.3).
    out["retention_pct"] = np.floor(1000.0 * out["active_customers"] / out["cohort_size"] + 0.5 + 1e-9) / 10
    return out.sort_values(["cohort_month", "month_index"]).reset_index(drop=True)


def sql_cohorts() -> pd.DataFrame:
    with db.get_engine().connect() as conn:
        df = pd.read_sql(text("SELECT cohort_month, month_index, cohort_size, active_customers, "
                              "retention_pct::float AS retention_pct FROM mart.v_retail_cohort_retention "
                              "ORDER BY cohort_month, month_index"), conn)
    df["cohort_month"] = pd.to_datetime(df["cohort_month"])
    return df


def compare() -> dict:
    mine, theirs = compute_cohorts(load_lines()), sql_cohorts()
    problems = []
    if len(mine) != len(theirs):
        problems.append(f"row counts differ: pandas {len(mine)}, sql {len(theirs)}")
    else:
        for col in ("cohort_month", "month_index", "cohort_size", "active_customers"):
            wrong = int((mine[col].to_numpy() != theirs[col].to_numpy()).sum())
            if wrong:
                problems.append(f"{col}: {wrong} rows differ")
        wrong = int(((mine["retention_pct"] - theirs["retention_pct"]).abs() > 0.05).sum())
        if wrong:
            problems.append(f"retention_pct: {wrong} rows differ by more than 0.05")
    return {"rows": len(mine), "problems": problems}


def main() -> int:
    result = compare()
    print(f"cohort rows: {result['rows']}")
    print("MATCH: pandas and SQL agree." if not result["problems"]
          else "DIFFERENCES FOUND:\n  " + "\n  ".join(result["problems"]))
    return 1 if result["problems"] else 0


if __name__ == "__main__":
    sys.exit(main())