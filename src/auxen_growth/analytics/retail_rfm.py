"""RFM in pandas: an independent cross-check of the SQL table mart.retail_rfm (blueprint 11 and test T-12).

Plain words: R is how recently a customer bought, F how often, M how much. Each is scored 1 to 5 (5 is best) by cutting
the customers into five equal-sized groups.

How ties and group sizes are handled (the same as the SQL, written out so you can check it):
- Customers are lined up in order of the measure, ties broken by customer_key. Then they are cut into 5 groups.
- When the number of customers does not divide by 5, the first groups get one extra customer each (this is exactly what
  SQL NTILE does). ntile_positions() below does the same thing.
- The blueprint suggested pd.qcut(rank(method='first')). It is NOT the same: qcut puts the extra customers in the middle
  groups, so it gives different scores whenever the customer count is not divisible by 5. qcut_scores() is kept only so
  the notebook can measure how different the answer would be.
- Recency counts from the day after the last date in the data and uses the customer's last line of ANY kind, so a refund
  after the last purchase moves a customer's recency (this mirrors the SQL view exactly).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from sqlalchemy import text

from .. import db
from ..config import ROOT
from ..gates import GateResult, gate_check
from .retail_data import load_sales_lines, require_object

RFM_PATH = ROOT / "config" / "rfm_segments.yaml"
BUCKETS = 5
SCORE_COLUMNS = ("r_score", "f_score", "m_score")


def ntile_positions(n: int, buckets: int = BUCKETS) -> np.ndarray:
    """Group number (1 to buckets) for each of n rows already lined up in order. Group sizes differ by at most one and
    the bigger groups come first, which is what SQL NTILE does."""
    if n <= 0:
        return np.array([], dtype=int)
    base, extra = divmod(n, buckets)
    sizes = np.full(buckets, base, dtype=int)
    sizes[:extra] += 1
    return np.repeat(np.arange(1, buckets + 1), sizes)


def ntile_scores(df: pd.DataFrame, value_col: str, ascending: bool, key_col: str = "customer_key") -> pd.Series:
    """Score each row 1 to 5 by value_col (ties broken by key_col, smallest key first), like NTILE(5) OVER (ORDER BY ...)."""
    order = df.sort_values([value_col, key_col], ascending=[ascending, True], kind="mergesort").index
    scores = pd.Series(0, index=df.index, dtype="int64")
    scores.loc[order] = ntile_positions(len(df))
    return scores


def qcut_scores(df: pd.DataFrame, value_col: str, ascending: bool, key_col: str = "customer_key") -> pd.Series:
    """The blueprint's suggested method (pd.qcut on a first-occurrence rank). NOT used for the cross-check, see the top
    of this file. Kept to measure how many customers would get a different score."""
    order = df.sort_values([value_col, key_col], ascending=[ascending, True], kind="mergesort").index
    rank = pd.Series(np.arange(1, len(df) + 1), index=order).reindex(df.index)
    return pd.qcut(rank, BUCKETS, labels=False).astype("int64") + 1


def customer_table(lines: pd.DataFrame) -> pd.DataFrame:
    """One row per customer who has at least one sale line: recency_days, frequency, monetary_e4 (money x 10,000)."""
    snapshot = lines["order_date"].max() + pd.Timedelta(days=1)
    mine = lines[lines["customer_key"].notna()]
    last = mine.groupby("customer_key")["order_date"].max().rename("last_purchase")
    sales = mine[~mine["is_return"]]
    frequency = sales.groupby("customer_key")["invoice_no"].nunique().rename("frequency")
    monetary = sales.groupby("customer_key")["amount_e4"].sum().rename("monetary_e4")
    table = pd.concat([frequency, monetary], axis=1).join(last, how="left").reset_index()
    table["customer_key"] = table["customer_key"].astype("int64")
    table["recency_days"] = (snapshot - table["last_purchase"]).dt.days.astype("int64")
    table["frequency"] = table["frequency"].astype("int64")
    return table.drop(columns="last_purchase").sort_values("customer_key").reset_index(drop=True)


def load_segment_rules(path: Path | str = RFM_PATH) -> list[dict]:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    segments = data.get("segments") or []
    if not segments:
        raise ValueError(f"{path} has no segments")
    return segments


def assign_segments(df: pd.DataFrame, rules: list[dict]) -> pd.Series:
    """First matching rule wins. A customer no rule matches is 'Unclassified' (the last rule has no bounds, so this
    should not happen)."""
    segment = pd.Series("Unclassified", index=df.index, dtype=object)
    open_rows = pd.Series(True, index=df.index)
    for rule in rules:
        hit = open_rows.copy()
        for col, low, high in (("r_score", "r_min", "r_max"), ("f_score", "f_min", "f_max"), ("m_score", "m_min", "m_max")):
            if rule.get(low) is not None:
                hit &= df[col] >= rule[low]
            if rule.get(high) is not None:
                hit &= df[col] <= rule[high]
        segment[hit] = rule["name"]
        open_rows &= ~hit
    return segment


def compute_rfm(lines: pd.DataFrame, rules: list[dict] | None = None) -> pd.DataFrame:
    """The whole pandas RFM: customer_key, recency_days, frequency, monetary_e4, r_score, f_score, m_score, segment."""
    table = customer_table(lines)
    table["r_score"] = ntile_scores(table, "recency_days", ascending=False)      # longest ago gets the lowest score
    table["f_score"] = ntile_scores(table, "frequency", ascending=True)
    table["m_score"] = ntile_scores(table, "monetary_e4", ascending=True)
    table["segment"] = assign_segments(table, rules or load_segment_rules())
    return table


def rfm_gate(n_customers: int) -> GateResult:
    """Test T-16: RFM needs enough customers (gate rfm_min_clients). Auxen fails it, the retail file passes."""
    return gate_check("rfm_min_clients", n_customers)


def segment_summary(rfm: pd.DataFrame) -> pd.DataFrame:
    """Same columns as the SQL view mart.v_retail_rfm_segments."""
    grouped = rfm.groupby("segment")
    out = pd.DataFrame({
        "customers": grouped.size(),
        "revenue": grouped["monetary_e4"].sum() / 10000,
        "avg_recency_days": grouped["recency_days"].mean(),
        "avg_frequency": grouped["frequency"].mean(),
        "avg_monetary": grouped["monetary_e4"].mean() / 10000,
    })
    return out.reset_index().sort_values("revenue", ascending=False).reset_index(drop=True)


def qcut_disagreement(rfm: pd.DataFrame) -> dict:
    """How many customers would get a different score if the blueprint's qcut method were used instead of NTILE."""
    out = {"customers": len(rfm)}
    for col, source, ascending in (("r_score", "recency_days", False), ("f_score", "frequency", True), ("m_score", "monetary_e4", True)):
        out[col] = int((qcut_scores(rfm, source, ascending) != rfm[col]).sum())
    return out


@dataclass
class RfmComparison:
    customers_sql: int
    customers_pandas: int
    only_in_sql: int
    only_in_pandas: int
    field_mismatches: dict = field(default_factory=dict)       # column -> number of customers that differ
    segment_counts: pd.DataFrame = None                         # segment, sql, pandas, equal

    @property
    def identical_segment_counts(self) -> bool:
        return bool(self.segment_counts["equal"].all()) if self.segment_counts is not None and len(self.segment_counts) else True

    @property
    def passed(self) -> bool:
        """T-12: same customers, same segment counts, and no customer with a different score or segment."""
        return (self.only_in_sql == 0 and self.only_in_pandas == 0 and self.identical_segment_counts
                and all(v == 0 for v in self.field_mismatches.values()))


def load_sql_rfm(engine=None) -> pd.DataFrame:
    engine = engine or db.get_engine()
    require_object(engine, "mart.v_retail_rfm_scored")
    with engine.connect() as conn:
        return pd.read_sql(text(
            "SELECT customer_key, recency_days, frequency, ROUND(monetary * 10000)::bigint AS monetary_e4, "
            "r_score, f_score, m_score, segment FROM mart.v_retail_rfm_scored ORDER BY customer_key"), conn)


def compare_with_sql(engine=None, lines: pd.DataFrame | None = None) -> RfmComparison:
    """Test T-12: recompute RFM in pandas from the fact lines and compare with the SQL view, customer by customer."""
    engine = engine or db.get_engine()
    lines = load_sales_lines(engine) if lines is None else lines
    mine, theirs = compute_rfm(lines), load_sql_rfm(engine)
    joined = mine.merge(theirs, on="customer_key", how="outer", suffixes=("_pd", "_sql"), indicator=True)
    both = joined[joined["_merge"] == "both"]
    mismatches = {}
    for col in ("recency_days", "frequency", "monetary_e4", "r_score", "f_score", "m_score", "segment"):
        mismatches[col] = int((both[f"{col}_pd"] != both[f"{col}_sql"]).sum())
    counts = pd.DataFrame({"sql": theirs["segment"].value_counts(), "pandas": mine["segment"].value_counts()}).fillna(0).astype(int)
    counts["equal"] = counts["sql"] == counts["pandas"]
    return RfmComparison(len(theirs), len(mine), int((joined["_merge"] == "right_only").sum()),
                         int((joined["_merge"] == "left_only").sum()), mismatches, counts.reset_index(names="segment"))
