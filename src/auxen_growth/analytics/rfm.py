"""RFM in pandas: an independent second calculation to cross-check the SQL (mart.v_retail_rfm_scored).

Business question: who are the best customers, who is slipping away, and is the SQL answer right?
Why it matters:    if two independent calculations agree, a bug in one of them would have shown up.
How to read it:    compare() must return no differences. Scores run 1 to 5, and 5 is best.

The SQL splits customers into 5 equal groups with NTILE. This code does the same split by hand (ntile_scores),
so the group sizes match exactly even when the number of customers is not a multiple of 5.

    python -m auxen_growth.analytics.rfm      print the comparison on the loaded retail data
"""
import sys

import pandas as pd
import yaml
from sqlalchemy import text

from .. import db
from ..config import ROOT
from .retail_lines import load_lines

SEGMENTS_PATH = ROOT / "config" / "rfm_segments.yaml"


def ntile_scores(order: pd.Series, groups: int = 5) -> pd.Series:
    """Score 1..groups by position: the first group gets the lowest values. Same rule as SQL NTILE."""
    n = len(order)
    base, extra = divmod(n, groups)
    position = order.rank(method="first").astype(int) - 1       # 0-based position after sorting
    big = extra * (base + 1)                                    # rows that sit in the larger groups
    score = [p // (base + 1) + 1 if p < big else extra + (p - big) // base + 1 for p in position]
    return pd.Series(score, index=order.index)


def compute_rfm(lines: pd.DataFrame) -> pd.DataFrame:
    """One row per customer. Frequency and money ignore return lines, like the SQL."""
    known = lines[lines["customer_key"].notna()]
    snapshot = lines["date_value"].max() + pd.Timedelta(days=1)   # the day after the last date in the data
    sales = known[~known["is_return"]]
    cust = sales.groupby("customer_key").agg(frequency=("invoice_no", "nunique"), monetary=("line_amount", "sum"))
    # As written in the SQL, the last date counts EVERY line of the customer, returns included.
    cust["last_purchase"] = known[known["customer_key"].isin(cust.index)].groupby("customer_key")["date_value"].max()
    cust["recency_days"] = (snapshot - cust["last_purchase"]).dt.days
    # Sort keys include customer_key, so ties are broken exactly as in the SQL.
    cust = cust.reset_index()
    r_order = cust.sort_values(["recency_days", "customer_key"], ascending=[False, True])
    f_order = cust.sort_values(["frequency", "customer_key"])
    m_order = cust.sort_values(["monetary", "customer_key"])
    cust["r_score"] = ntile_scores(pd.Series(range(len(r_order)), index=r_order.index)).reindex(cust.index)
    cust["f_score"] = ntile_scores(pd.Series(range(len(f_order)), index=f_order.index)).reindex(cust.index)
    cust["m_score"] = ntile_scores(pd.Series(range(len(m_order)), index=m_order.index)).reindex(cust.index)
    return cust.set_index("customer_key")[["recency_days", "frequency", "monetary", "r_score", "f_score", "m_score"]]


def assign_segments(rfm: pd.DataFrame, rules: list[dict] | None = None) -> pd.Series:
    """First matching rule wins, from config/rfm_segments.yaml. No match gives 'Unclassified' (as in the SQL)."""
    if rules is None:
        rules = yaml.safe_load(SEGMENTS_PATH.read_text(encoding="utf-8"))["segments"]

    def pick(row) -> str:
        for rule in rules:
            ok = True
            for col in ("r", "f", "m"):
                score = row[f"{col}_score"]
                if rule.get(f"{col}_min") is not None and score < rule[f"{col}_min"]:
                    ok = False
                if rule.get(f"{col}_max") is not None and score > rule[f"{col}_max"]:
                    ok = False
            if ok:
                return rule["name"]
        return "Unclassified"

    return rfm.apply(pick, axis=1)


def sql_rfm() -> pd.DataFrame:
    with db.get_engine().connect() as conn:
        df = pd.read_sql(text("SELECT customer_key, recency_days, frequency, monetary::float AS monetary, "
                              "r_score, f_score, m_score, segment FROM mart.v_retail_rfm_scored"), conn)
    return df.set_index("customer_key")


def compare() -> dict:
    """Run both calculations and list every difference. An empty list of differences means they agree."""
    mine = compute_rfm(load_lines())
    mine["segment"] = assign_segments(mine)
    theirs = sql_rfm()
    joined = mine.add_suffix("_pandas").join(theirs.add_suffix("_sql"), how="outer")
    problems = []
    if joined["frequency_pandas"].isna().any() or joined["frequency_sql"].isna().any():
        problems.append("the two calculations do not list the same customers")
    both = joined.dropna(subset=["frequency_pandas", "frequency_sql"])
    for col in ("recency_days", "frequency", "r_score", "f_score", "m_score", "segment"):
        wrong = int((both[f"{col}_pandas"] != both[f"{col}_sql"]).sum())
        if wrong:
            problems.append(f"{col}: {wrong} customers differ")
    money = int(((both["monetary_pandas"] - both["monetary_sql"]).abs() > 0.01).sum())
    if money:
        problems.append(f"monetary: {money} customers differ by more than 0.01")
    counts = pd.DataFrame({"pandas": mine["segment"].value_counts(), "sql": theirs["segment"].value_counts()}).fillna(0).astype(int)
    return {"customers": len(mine), "problems": problems, "segment_counts": counts}


def main() -> int:
    result = compare()
    print(f"customers: {result['customers']}")
    print(result["segment_counts"].to_string())
    print("MATCH: pandas and SQL agree on every customer." if not result["problems"]
          else "DIFFERENCES FOUND:\n  " + "\n  ".join(result["problems"]))
    return 1 if result["problems"] else 0


if __name__ == "__main__":
    sys.exit(main())