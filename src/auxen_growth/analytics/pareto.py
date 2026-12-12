"""Pareto and ABC classes in pandas, to cross-check mart.v_retail_pareto_customers and _products.

Business question: how few customers or products bring most of the revenue?
Why it matters:    it shows where losing one thing would hurt most, and what a long tail contributes.
How to read it:    entities are ranked by revenue. cum_share is the running share of total revenue.
                   Class A is the first 80% of revenue, B the next 15%, C the last 5%. Returns are left out.

    python -m auxen_growth.analytics.pareto    print the comparison on the loaded retail data
"""
import sys

import pandas as pd
from sqlalchemy import text

from .. import db
from .retail_lines import load_lines

KEYS = {"customers": "customer_key", "products": "product_key"}


def compute_pareto(lines: pd.DataFrame, by: str) -> pd.DataFrame:
    key = KEYS[by]
    sales = lines[~lines["is_return"]]
    if by == "customers":
        sales = sales[sales["customer_key"].notna()]
    revenue = sales.groupby(key)["line_amount"].sum().rename("revenue").reset_index()
    revenue["revenue"] = revenue["revenue"].round(6)   # float sums can differ by 1e-9: round so exact ties stay ties
    revenue = revenue.sort_values(["revenue", key], ascending=[False, True]).reset_index(drop=True)   # same tie rule as SQL
    revenue["cum_share"] = revenue["revenue"].cumsum() / revenue["revenue"].sum()
    revenue["entity_pct"] = (revenue.index + 1) / len(revenue)
    revenue["abc_class"] = pd.cut(revenue["cum_share"], bins=[-float("inf"), 0.80, 0.95, float("inf")],
                                  labels=["A", "B", "C"]).astype(str)
    return revenue.rename(columns={key: "entity_key"})


def sql_pareto(by: str) -> pd.DataFrame:
    with db.get_engine().connect() as conn:
        df = pd.read_sql(text(f"SELECT entity_key, revenue::float AS revenue, cum_share::float AS cum_share, "
                              f"entity_pct::float AS entity_pct, abc_class FROM mart.v_retail_pareto_{by} "
                              f"ORDER BY revenue DESC, entity_key"), conn)
    return df


def compare(by: str) -> dict:
    mine, theirs = compute_pareto(load_lines(), by), sql_pareto(by)
    problems = []
    if len(mine) != len(theirs):
        problems.append(f"row counts differ: pandas {len(mine)}, sql {len(theirs)}")
    else:
        if (mine["entity_key"].to_numpy() != theirs["entity_key"].to_numpy()).any():
            problems.append("the ranking order differs")
        if (mine["abc_class"].to_numpy() != theirs["abc_class"].to_numpy()).any():
            problems.append("abc_class differs for some rows")
        if ((mine["cum_share"] - theirs["cum_share"]).abs() > 1e-6).any():
            problems.append("cum_share differs by more than 0.000001")
    classes = mine.groupby("abc_class").agg(entities=("entity_key", "count"), revenue=("revenue", "sum"))
    return {"entities": len(mine), "problems": problems, "classes": classes}


def main() -> int:
    bad = 0
    for by in KEYS:
        result = compare(by)
        print(f"--- {by}: {result['entities']}")
        print(result["classes"].round(0).to_string())
        print("MATCH: pandas and SQL agree." if not result["problems"]
              else "DIFFERENCES FOUND:\n  " + "\n  ".join(result["problems"]))
        bad += bool(result["problems"])
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())