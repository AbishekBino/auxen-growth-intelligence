"""Cohort retention in pandas: an independent cross-check of the SQL view mart.v_retail_cohort_retention (test T-13).

A cohort is the group of customers whose FIRST order was in the same month. month_index 0 is that month, 1 the next, and
so on. retention is the share of the cohort that ordered again in that month. Cells after the last month in the data are
absent (they have not happened yet), not zero: that is right-censoring.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from sqlalchemy import text

from .. import db
from .retail_data import load_sales_lines, require_object


def cohort_retention(lines: pd.DataFrame) -> pd.DataFrame:
    """cohort_month, month_index, cohort_size, active_customers, retention_tenths (retention percent x 10, rounded half
    up like SQL ROUND) and retention_pct. Only customers with an id and only sale lines count."""
    sales = lines[(~lines["is_return"]) & lines["customer_key"].notna()]
    orders = pd.DataFrame({
        "customer_key": sales["customer_key"].astype("int64"),
        "order_month": sales["order_date"].dt.to_period("M").dt.to_timestamp(),
    }).drop_duplicates()
    first = orders.groupby("customer_key")["order_month"].min().rename("cohort_month")
    orders = orders.join(first, on="customer_key")
    orders["month_index"] = ((orders["order_month"].dt.year - orders["cohort_month"].dt.year) * 12
                             + orders["order_month"].dt.month - orders["cohort_month"].dt.month).astype("int64")
    sizes = first.groupby(first).size().rename("cohort_size")
    active = orders.groupby(["cohort_month", "month_index"]).size().rename("active_customers").reset_index()
    out = active.join(sizes, on="cohort_month")
    out["retention_tenths"] = ((2000 * out["active_customers"] + out["cohort_size"]) // (2 * out["cohort_size"])).astype("int64")
    out["retention_pct"] = out["retention_tenths"] / 10
    return out.sort_values(["cohort_month", "month_index"]).reset_index(drop=True)


def retention_matrix(retention: pd.DataFrame) -> pd.DataFrame:
    """Rows are cohort months, columns are month_index, cells are retention percent (empty where not yet observed)."""
    return retention.pivot(index="cohort_month", columns="month_index", values="retention_pct")


def load_sql_cohorts(engine=None) -> pd.DataFrame:
    engine = engine or db.get_engine()
    require_object(engine, "mart.v_retail_cohort_retention")
    with engine.connect() as conn:
        out = pd.read_sql(text(
            "SELECT cohort_month, month_index, cohort_size, active_customers, "
            "ROUND(retention_pct * 10)::int AS retention_tenths FROM mart.v_retail_cohort_retention "
            "ORDER BY cohort_month, month_index"), conn)
    out["cohort_month"] = pd.to_datetime(out["cohort_month"])
    for col in ("month_index", "cohort_size", "active_customers", "retention_tenths"):
        out[col] = out[col].astype("int64")
    return out


@dataclass
class CohortComparison:
    cells_sql: int
    cells_pandas: int
    only_in_sql: int
    only_in_pandas: int
    differing_cells: int
    sampled_cohort: str | None = None
    sampled_cohort_cells: int = 0
    sampled_cohort_differing: int = 0

    @property
    def passed(self) -> bool:
        """T-13: every cohort cell exists on both sides with the same sizes, counts and retention."""
        return (self.only_in_sql == 0 and self.only_in_pandas == 0 and self.differing_cells == 0
                and self.cells_sql == self.cells_pandas and self.cells_sql > 0)


def compare_with_sql(engine=None, lines: pd.DataFrame | None = None, sample_cohort: str | None = None) -> CohortComparison:
    """Test T-13. Compares EVERY cohort cell. sample_cohort ('2010-03' say) also reports that cohort on its own; with no
    value, the largest cohort is reported."""
    engine = engine or db.get_engine()
    lines = load_sales_lines(engine) if lines is None else lines
    mine, theirs = cohort_retention(lines), load_sql_cohorts(engine)
    keys = ["cohort_month", "month_index"]
    cols = ["cohort_size", "active_customers", "retention_tenths"]
    joined = mine[keys + cols].merge(theirs[keys + cols], on=keys, how="outer", suffixes=("_pd", "_sql"), indicator=True)
    both = joined[joined["_merge"] == "both"]
    differ = np.zeros(len(both), dtype=bool)
    for col in cols:
        differ |= (both[f"{col}_pd"] != both[f"{col}_sql"]).to_numpy()
    result = CohortComparison(len(theirs), len(mine), int((joined["_merge"] == "right_only").sum()),
                              int((joined["_merge"] == "left_only").sum()), int(differ.sum()))
    if len(mine):
        if sample_cohort:
            chosen = pd.Timestamp(sample_cohort + "-01") if len(sample_cohort) == 7 else pd.Timestamp(sample_cohort)
        else:
            chosen = mine.loc[mine["cohort_size"].idxmax(), "cohort_month"]
        rows = both[both["cohort_month"] == chosen]
        result.sampled_cohort = chosen.strftime("%Y-%m")
        result.sampled_cohort_cells = len(rows)
        result.sampled_cohort_differing = int(differ[(both["cohort_month"] == chosen).to_numpy()].sum())
    return result
