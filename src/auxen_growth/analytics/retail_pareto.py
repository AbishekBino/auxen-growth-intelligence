"""Pareto (ABC) in pandas: an independent cross-check of the SQL views v_retail_pareto_customers and
v_retail_pareto_products (test T-14).

Entities (customers or products) are ranked by revenue, biggest first (ties: smaller key first). cum_share is the running
share of total revenue. Class A is the first 80 percent of revenue, B up to 95 percent, C the rest. The class boundaries are
compared with whole numbers (cum x 100 against 80 x total), so a customer sitting exactly on 80 percent is classed the same
way as in SQL.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from sqlalchemy import text

from .. import db
from .retail_data import load_sales_lines, require_object

ENTITIES = {
    "customers": {"view": "mart.v_retail_pareto_customers", "key": "customer_key", "drop_empty_key": True},
    "products": {"view": "mart.v_retail_pareto_products", "key": "product_key", "drop_empty_key": False},
}
SHARE_TOLERANCE = 1e-9          # float division in pandas vs exact division in SQL
OVERFLOW_LIMIT = 9 * 10**16     # cum x 100 must fit in a 64-bit integer


def pareto_table(lines: pd.DataFrame, entity: str = "customers") -> pd.DataFrame:
    """entity_key, revenue_e4, cum_share, entity_pct, abc_class, ranked biggest first."""
    spec = ENTITIES[entity]
    sales = lines[~lines["is_return"]]
    if spec["drop_empty_key"]:
        sales = sales[sales[spec["key"]].notna()]
    revenue = sales.groupby(spec["key"])["amount_e4"].sum().rename("revenue_e4").reset_index()
    revenue = revenue.rename(columns={spec["key"]: "entity_key"})
    revenue["entity_key"] = revenue["entity_key"].astype("int64")
    revenue = revenue.sort_values(["revenue_e4", "entity_key"], ascending=[False, True], kind="mergesort").reset_index(drop=True)
    total = int(revenue["revenue_e4"].sum())
    if total >= OVERFLOW_LIMIT:
        raise ValueError("revenue is too large for the exact whole-number comparison")
    cum = revenue["revenue_e4"].cumsum()
    revenue["cum_share"] = cum / total if total else np.nan
    revenue["entity_pct"] = (np.arange(1, len(revenue) + 1)) / len(revenue)
    revenue["abc_class"] = np.where(cum * 100 <= 80 * total, "A", np.where(cum * 100 <= 95 * total, "B", "C"))
    return revenue


def share_at_entity_pct(table: pd.DataFrame, pct: float = 0.20) -> float:
    """Cumulative revenue share held by the top pct of entities (the last row with entity_pct <= pct)."""
    inside = table[table["entity_pct"] <= pct + 1e-12]
    return float(inside["cum_share"].iloc[-1]) if len(inside) else 0.0


def load_sql_pareto(entity: str = "customers", engine=None) -> pd.DataFrame:
    engine = engine or db.get_engine()
    view = ENTITIES[entity]["view"]
    require_object(engine, view)
    with engine.connect() as conn:
        out = pd.read_sql(text(
            f"SELECT entity_key, ROUND(revenue * 10000)::bigint AS revenue_e4, cum_share::float8 AS cum_share, "
            f"entity_pct::float8 AS entity_pct, abc_class FROM {view} ORDER BY revenue DESC, entity_key"), conn)
    out["entity_key"] = out["entity_key"].astype("int64")
    return out


@dataclass
class ParetoComparison:
    entity: str
    entities_sql: int
    entities_pandas: int
    differing_revenue: int
    differing_class: int
    max_share_gap: float
    share_at_20_sql: float
    share_at_20_pandas: float
    order_identical: bool

    @property
    def passed(self) -> bool:
        """T-14: same ranking, same classes, same revenue, and the same cum_share at the 20 percent mark."""
        return (self.entities_sql == self.entities_pandas and self.entities_sql > 0 and self.order_identical
                and self.differing_revenue == 0 and self.differing_class == 0 and self.max_share_gap <= SHARE_TOLERANCE
                and abs(self.share_at_20_sql - self.share_at_20_pandas) <= SHARE_TOLERANCE)


def compare_with_sql(entity: str = "customers", engine=None, lines: pd.DataFrame | None = None) -> ParetoComparison:
    """Test T-14 for customers or products."""
    engine = engine or db.get_engine()
    lines = load_sales_lines(engine) if lines is None else lines
    mine, theirs = pareto_table(lines, entity), load_sql_pareto(entity, engine)
    same_size = len(mine) == len(theirs)
    if same_size and len(mine):
        order_identical = bool((mine["entity_key"].to_numpy() == theirs["entity_key"].to_numpy()).all())
        revenue_diff = int((mine["revenue_e4"].to_numpy() != theirs["revenue_e4"].to_numpy()).sum())
        class_diff = int((mine["abc_class"].to_numpy() != theirs["abc_class"].to_numpy()).sum())
        gap = float(np.abs(mine["cum_share"].to_numpy() - theirs["cum_share"].to_numpy()).max())
    else:
        order_identical, revenue_diff, class_diff, gap = False, len(mine), len(mine), float("inf")
    return ParetoComparison(entity, len(theirs), len(mine), revenue_diff, class_diff, gap,
                            share_at_entity_pct(theirs), share_at_entity_pct(mine), order_identical)
