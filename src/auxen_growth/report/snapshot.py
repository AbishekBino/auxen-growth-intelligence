"""snapshot: write the headline KPIs into mart.kpi_snapshot, so reports and decks read one table instead of redoing the maths.

Every number comes from the warehouse tables and views (the same ones the dashboards use), and the "as of" date comes
from the data, never from today's date. A scope with no data is skipped, not faked. KPI names match docs/kpi_dictionary.md.
"""
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import text

from .. import db
from ..config import ROOT

SQL_FILE = ROOT / "sql" / "02a_kpi_snapshot.sql"

# Auxen: one query, one row. Percentages use one decimal and money two, exactly like the views, so numbers match them.
AUXEN_SQL = """
WITH l AS (
  SELECT COUNT(*) AS leads,
         COUNT(*) FILTER (WHERE qualified_flag) AS qualified,
         COUNT(*) FILTER (WHERE outcome = 'won') AS won,
         COUNT(*) FILTER (WHERE outcome IN ('won', 'lost')) AS decided,
         COALESCE(SUM(revenue_inr), 0) AS cohort_revenue,
         COALESCE(SUM(revenue_inr) FILTER (WHERE outcome = 'won'), 0) AS won_revenue,
         COUNT(days_to_close) FILTER (WHERE outcome = 'won') AS won_with_days,
         (percentile_cont(0.5) WITHIN GROUP (ORDER BY days_to_close) FILTER (WHERE outcome = 'won'))::numeric AS median_close
  FROM mart.fact_lead
),
p AS (
  SELECT COUNT(*) AS projects, COALESCE(SUM(revenue_inr), 0) AS booked_revenue,
         COUNT(*) FILTER (WHERE costs_recorded) AS costed,
         SUM(gross_profit_inr) FILTER (WHERE costs_recorded) AS profit,
         SUM(revenue_inr) FILTER (WHERE costs_recorded) AS costed_revenue
  FROM mart.fact_project
),
c AS (SELECT clients, repeat_rate_pct FROM mart.v_repeat_clients),
s AS (
  SELECT COUNT(*) AS posts,
         SUM(COALESCE(saves, 0) + COALESCE(shares, 0)) AS saved_shared, SUM(reach) AS reach
  FROM mart.fact_post WHERE (saves IS NOT NULL OR shares IS NOT NULL) AND reach > 0
)
SELECT
  l.leads, l.qualified, l.won, l.decided, l.cohort_revenue, l.won_revenue, l.won_with_days, l.median_close,
  p.projects, p.booked_revenue, p.costed, p.profit, p.costed_revenue,
  c.clients, c.repeat_rate_pct, s.posts, s.saved_shared, s.reach
FROM l CROSS JOIN p CROSS JOIN s LEFT JOIN c ON true
"""

AS_OF_AUXEN = """
SELECT GREATEST((SELECT MAX(created_date) FROM mart.fact_lead), (SELECT MAX(outcome_date) FROM mart.fact_lead),
                (SELECT MAX(start_date) FROM mart.fact_project))
"""

RETAIL_SQL = "SELECT net_revenue, orders, active_customers, aov, return_rate_pct FROM mart.v_retail_kpis"
AS_OF_RETAIL = "SELECT MAX(d.date_value) FROM mart.fact_sales_line f JOIN mart.dim_date d ON d.date_key = f.date_key"


@dataclass
class SnapshotResult:
    status: str                                   # success | skipped
    rows: int = 0
    scopes: dict[str, date] = field(default_factory=dict)
    message: str = ""


def _pct(part, whole):
    return None if not whole else round(100 * part / whole, 1)


def _money(value):
    return None if value is None else round(value, 2)


def auxen_rows(r) -> list[tuple]:
    """(kpi, value, n) for the Auxen scope, from the single row returned by AUXEN_SQL."""
    return [
        ("leads", r["leads"], r["leads"]),
        ("qualified_rate_pct", _pct(r["qualified"], r["leads"]), r["leads"]),
        ("win_rate_pct", _pct(r["won"], r["leads"]), r["leads"]),
        ("decided_win_rate_pct", _pct(r["won"], r["decided"]), r["decided"]),
        ("cohort_revenue_inr", _money(r["cohort_revenue"]), r["leads"]),
        ("booked_revenue_inr", _money(r["booked_revenue"]), r["projects"]),
        ("avg_deal_value_inr", None if not r["won"] else _money(r["won_revenue"] / r["won"]), r["won"]),
        ("revenue_per_lead_inr", None if not r["leads"] else _money(r["cohort_revenue"] / r["leads"]), r["leads"]),
        ("median_days_to_close", None if r["median_close"] is None else round(r["median_close"], 1), r["won_with_days"]),
        ("repeat_client_rate_pct", r["repeat_rate_pct"], r["clients"]),
        ("gross_margin_pct", _pct(r["profit"], r["costed_revenue"]) if r["costed_revenue"] else None, r["costed"]),
        ("save_share_rate_pct", _pct(r["saved_shared"], r["reach"]), r["posts"]),
    ]


def retail_rows(r) -> list[tuple]:
    return [
        ("net_revenue_gbp", r["net_revenue"], r["orders"]),
        ("orders", r["orders"], r["orders"]),
        ("active_customers", r["active_customers"], r["active_customers"]),
        ("aov_gbp", r["aov"], r["orders"]),
        ("return_rate_pct", r["return_rate_pct"], r["orders"]),
    ]


def write_snapshot(run_id: int) -> SnapshotResult:
    """Write (or replace) this run's KPI rows. Auxen and retail are separate scopes; a scope with no data is skipped."""
    db.run_sql_file(SQL_FILE)                       # creates the table if it is not there yet (safe to repeat)
    out, scopes, skipped = [], {}, []
    with db.get_engine().begin() as conn:
        if conn.execute(text("SELECT to_regclass('mart.fact_lead')")).scalar() is None:
            return SnapshotResult("skipped", message="the warehouse is not built yet; run build-marts first")
        as_of = conn.execute(text(AS_OF_AUXEN)).scalar()
        if as_of is None:
            skipped.append("auxen (no leads or projects)")
        else:
            row = conn.execute(text(AUXEN_SQL)).mappings().one()
            out += [("auxen", as_of, *k) for k in auxen_rows(row)]
            scopes["auxen"] = as_of
        if conn.execute(text("SELECT to_regclass('mart.v_retail_kpis')")).scalar() is None \
                or (as_of_r := conn.execute(text(AS_OF_RETAIL)).scalar()) is None:
            skipped.append("retail (not loaded)")
        else:
            row = conn.execute(text(RETAIL_SQL)).mappings().one()
            out += [("retail", as_of_r, *k) for k in retail_rows(row)]
            scopes["retail"] = as_of_r
        if not out:
            return SnapshotResult("skipped", message="nothing to snapshot: " + "; ".join(skipped))
        conn.execute(text("DELETE FROM mart.kpi_snapshot WHERE run_id = :run"), {"run": run_id})
        conn.execute(
            text("INSERT INTO mart.kpi_snapshot (run_id, snapshot_date, scope, kpi, value, n) "
                 "VALUES (:run, :d, :scope, :kpi, :value, :n)"),
            [{"run": run_id, "d": d, "scope": sc, "kpi": k, "value": v, "n": n} for sc, d, k, v, n in out])
    message = f"{len(out)} KPI(s) written for " + ", ".join(f"{k} (as of {v})" for k, v in scopes.items())
    if skipped:
        message += "; skipped: " + "; ".join(skipped)
    return SnapshotResult("success", len(out), scopes, message)
