"""Tableau Public extracts (Stage 17a): small aggregated CSV files, nothing at row level.

    python -m auxen_growth.report.make_tableau_extracts          # build the files, then run the privacy check
    python -m auxen_growth.report.make_tableau_extracts check    # only run the privacy check on the files already there

Why so strict: a Tableau Public workbook is public, and its data can usually be downloaded. So the Auxen files hold totals only:
no lead, client, project or post ids, no names, no free text, no source detail. Any group with fewer than MIN_GROUP records
behind it is merged into "Other (small groups)", and a revenue figure that rests on fewer than MIN_GROUP deals is left blank,
so a single client's deal can never be read off a chart.

The retail files are also totals (monthly, per country, per segment, per cohort), made from the public UCI Online Retail II data
(CC BY 4.0: credit Daqing Chen, UCI Machine Learning Repository). They contain no customer or invoice numbers either.

Files go to dashboard/tableau/extracts/. A scope with no data is skipped, not faked.
"""
from __future__ import annotations

import csv
import logging
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd
from sqlalchemy import text

from .. import db
from ..config import ROOT
from ..gates import load_gates
from . import snapshot

log = logging.getLogger("auxen_growth")

OUT_DIR = ROOT / "dashboard" / "tableau" / "extracts"
MIN_GROUP = 3                       # fewer records than this behind a number: merge the group or blank the money
OTHER = "Other (small groups)"

KPI_LABELS = {
    "leads": "Leads", "qualified_rate_pct": "Qualified rate (%)", "win_rate_pct": "Win rate (%)",
    "decided_win_rate_pct": "Decided win rate (%)", "cohort_revenue_inr": "Cohort revenue (INR)",
    "booked_revenue_inr": "Booked revenue (INR)", "avg_deal_value_inr": "Average deal value (INR)",
    "revenue_per_lead_inr": "Revenue per lead (INR)", "median_days_to_close": "Median days to close",
    "repeat_client_rate_pct": "Repeat client rate (%)", "gross_margin_pct": "Gross margin (%)",
    "save_share_rate_pct": "Save and share rate (%)",
    "net_revenue_gbp": "Net revenue (GBP)", "orders": "Orders", "active_customers": "Active customers",
    "aov_gbp": "Average order value (GBP)", "return_rate_pct": "Return rate (%)", "repeat_customer_rate_pct": "Repeat customer rate (%)",
}

# The exact columns of every file. The privacy check fails if a file has any other column.
FILES = {
    "auxen_kpis.csv": ["kpi", "label", "value", "n", "sufficient_n", "as_of"],
    "auxen_funnel.csv": ["stage_order", "stage", "leads", "share_of_leads_pct"],
    "auxen_monthly_trend.csv": ["month", "leads", "qualified", "won", "lost", "decided", "decided_win_rate_pct",
                                "cohort_revenue_inr", "revenue_hidden_small_n", "sufficient_n"],
    "auxen_revenue_by_service.csv": ["service", "projects", "revenue_inr", "share_pct", "revenue_hidden_small_n", "sufficient_n"],
    "retail_kpis.csv": ["kpi", "label", "value", "n", "as_of"],
    "retail_monthly_revenue.csv": ["month", "net_revenue", "orders", "active_customers", "aov", "mom_pct", "yoy_pct",
                                   "ytd_revenue", "is_partial_month"],
    "retail_country_revenue.csv": ["country_name", "net_revenue", "orders", "customers", "share_pct"],
    "retail_rfm_segments.csv": ["segment", "customers", "revenue", "avg_recency_days", "avg_frequency", "avg_monetary"],
    "retail_cohort_retention.csv": ["cohort_month", "month_index", "cohort_size", "active_customers", "retention_pct"],
}
FORBIDDEN_COLUMNS = {
    "lead_id", "client_id", "client_key", "project_id", "post_id", "customer_id", "customer_key", "invoice_no", "line_id",
    "name", "email", "phone", "source_detail", "utm_campaign", "instagram_media_id", "lost_reason_text", "notes",
}
MAX_ROWS = 2000                     # a file longer than this is not an aggregate
PII_PATTERNS = {
    "email": re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
    "phone": re.compile(r"(?<![\d.])(?:\+?91[\s-]?)?[6-9]\d{9}(?![\d.])"),
    "token": re.compile(r"\b(?:EAA[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_\-]{30,}|sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{30,}|ya29\.[0-9A-Za-z_\-]{20,})\b"),
}


@dataclass
class ExtractResult:
    written: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


# ---------- pure helpers (tested on their own) ----------

def merge_small_groups(df: pd.DataFrame, label_col: str, count_col: str, money_col: str, min_group: int = MIN_GROUP) -> pd.DataFrame:
    """Groups with fewer than min_group records are merged into one 'Other (small groups)' row. A row (merged or not) that still has
    fewer than min_group records behind it keeps its count but its money is blanked and revenue_hidden_small_n is True."""
    big = df[df[count_col] >= min_group].copy()
    small = df[df[count_col] < min_group]
    if len(small):
        big = pd.concat([big, pd.DataFrame([{label_col: OTHER, count_col: int(small[count_col].sum()), money_col: float(small[money_col].sum())}])],
                        ignore_index=True)
    big["revenue_hidden_small_n"] = big[count_col] < min_group
    big.loc[big["revenue_hidden_small_n"], money_col] = None
    return big.sort_values([count_col, label_col], ascending=[False, True]).reset_index(drop=True)


def hide_small_revenue(df: pd.DataFrame, count_col: str, money_col: str, min_group: int = MIN_GROUP) -> pd.DataFrame:
    """Blank the money in rows with fewer than min_group deals behind it."""
    out = df.copy()
    out["revenue_hidden_small_n"] = out[count_col] < min_group
    out.loc[out["revenue_hidden_small_n"], money_col] = None
    return out


# ---------- queries ----------

def _query(conn, sql: str) -> pd.DataFrame:
    return pd.read_sql(text(sql), conn)


def _exists(conn, name: str) -> bool:
    return conn.execute(text("SELECT to_regclass(:n) IS NOT NULL"), {"n": name}).scalar()


def auxen_frames(conn) -> dict[str, pd.DataFrame]:
    gates = load_gates()
    as_of = conn.execute(text(snapshot.AS_OF_AUXEN)).scalar()
    row = conn.execute(text(snapshot.AUXEN_SQL)).mappings().one()
    kpis = pd.DataFrame(snapshot.auxen_rows(row), columns=["kpi", "value", "n"])
    kpis["label"] = kpis["kpi"].map(KPI_LABELS)
    kpis["sufficient_n"] = kpis["n"].fillna(0) >= gates["comparison_min_n"]
    kpis["as_of"] = as_of
    kpis = kpis[FILES["auxen_kpis.csv"]]

    f = conn.execute(text("""SELECT COUNT(*) AS leads, COUNT(*) FILTER (WHERE qualified_flag) AS qualified,
                                    COUNT(*) FILTER (WHERE proposal_sent_date IS NOT NULL) AS proposals,
                                    COUNT(*) FILTER (WHERE outcome = 'won') AS won FROM mart.fact_lead""")).mappings().one()
    stages = [("Lead", f["leads"]), ("Qualified", f["qualified"]), ("Proposal sent", f["proposals"]), ("Won", f["won"])]
    funnel = pd.DataFrame({"stage_order": range(1, 5), "stage": [s for s, _ in stages], "leads": [int(c) for _, c in stages]})
    funnel["share_of_leads_pct"] = (100 * funnel["leads"] / f["leads"]).round(1) if f["leads"] else None

    monthly = _query(conn, """
        SELECT p.month, p.leads, p.qualified, p.won, COALESCE(l.lost, 0) AS lost, p.revenue_inr AS cohort_revenue_inr
        FROM mart.v_monthly_pipeline p
        LEFT JOIN (SELECT date_trunc('month', created_date)::date AS m, COUNT(*) FILTER (WHERE outcome = 'lost') AS lost
                   FROM mart.fact_lead GROUP BY 1) l ON l.m = p.month
        ORDER BY p.month""")
    monthly["cohort_revenue_inr"] = monthly["cohort_revenue_inr"].astype(float)
    monthly["decided"] = monthly["won"] + monthly["lost"]
    monthly["decided_win_rate_pct"] = (100 * monthly["won"] / monthly["decided"]).where(monthly["decided"] > 0).round(1)
    monthly = hide_small_revenue(monthly, "won", "cohort_revenue_inr")
    monthly["sufficient_n"] = monthly["decided"] >= gates["comparison_min_n"]
    monthly["month"] = pd.to_datetime(monthly["month"]).dt.strftime("%Y-%m-%d")
    monthly = monthly[FILES["auxen_monthly_trend.csv"]]

    svc = _query(conn, "SELECT service_code AS service, projects, revenue_inr FROM mart.v_service_profitability")
    svc["revenue_inr"] = svc["revenue_inr"].astype(float)
    svc = merge_small_groups(svc, "service", "projects", "revenue_inr")
    total = svc["revenue_inr"].sum()
    svc["share_pct"] = (100 * svc["revenue_inr"] / total).round(1) if total else None
    svc["sufficient_n"] = svc["projects"] >= gates["comparison_min_n"]
    svc = svc[FILES["auxen_revenue_by_service.csv"]]
    return {"auxen_kpis.csv": kpis, "auxen_funnel.csv": funnel, "auxen_monthly_trend.csv": monthly, "auxen_revenue_by_service.csv": svc}


def retail_frames(conn) -> dict[str, pd.DataFrame]:
    as_of = conn.execute(text(snapshot.AS_OF_RETAIL)).scalar()
    row = conn.execute(text(snapshot.RETAIL_SQL)).mappings().one()
    rep = conn.execute(text("""WITH per AS (SELECT customer_key, COUNT(DISTINCT invoice_no) AS inv FROM mart.fact_sales_line
                                            WHERE NOT is_return AND customer_key IS NOT NULL GROUP BY customer_key)
                               SELECT COUNT(*) AS c, COUNT(*) FILTER (WHERE inv >= 2) AS r FROM per""")).mappings().one()
    rows = list(snapshot.retail_rows(row)) + [("repeat_customer_rate_pct", snapshot._pct(rep["r"], rep["c"]), rep["c"])]
    kpis = pd.DataFrame(rows, columns=["kpi", "value", "n"])
    kpis["value"] = kpis["value"].astype(float)
    kpis["label"] = kpis["kpi"].map(KPI_LABELS)
    kpis["as_of"] = as_of
    out = {"retail_kpis.csv": kpis[FILES["retail_kpis.csv"]]}
    for name, view in [("retail_monthly_revenue.csv", "v_retail_monthly_revenue"), ("retail_country_revenue.csv", "v_retail_country_revenue"),
                       ("retail_rfm_segments.csv", "v_retail_rfm_segments"), ("retail_cohort_retention.csv", "v_retail_cohort_retention")]:
        frame = _query(conn, f"SELECT {', '.join(FILES[name])} FROM mart.{view}")
        for col in ("month", "cohort_month"):
            if col in frame:
                frame[col] = pd.to_datetime(frame[col]).dt.strftime("%Y-%m-%d")
        key = FILES[name][0]
        out[name] = frame.sort_values(FILES[name][:2] if name.endswith("retention.csv") else key).reset_index(drop=True)
    return out


README = """# Tableau extracts (aggregated only)

Made by `python -m auxen_growth.report.make_tableau_extracts`. Do not edit by hand: re-run the command.

Rules these files follow (checked by the same command, and by tests):
- Totals only. No lead, client, project, post, customer or invoice ids; no names, emails, phone numbers or free text.
- Auxen groups with fewer than {min_group} records are merged into "{other}". A revenue figure that rests on fewer than {min_group} deals is blank
  (`revenue_hidden_small_n` = True).
- A column called `sufficient_n` is False where there are fewer than the comparison gate (`comparison_min_n` in `config/gates.yaml`) decided
  records: grey those marks out and never rank them.

| File | One row per | Source view |
|---|---|---|
| auxen_kpis.csv | KPI | mart.fact_lead, mart.fact_project, mart.fact_post (same SQL as the KPI snapshot) |
| auxen_funnel.csv | funnel stage | mart.fact_lead |
| auxen_monthly_trend.csv | month a lead was created | mart.v_monthly_pipeline |
| auxen_revenue_by_service.csv | service group | mart.v_service_profitability |
| retail_kpis.csv | KPI | mart.v_retail_kpis |
| retail_monthly_revenue.csv | month | mart.v_retail_monthly_revenue |
| retail_country_revenue.csv | country | mart.v_retail_country_revenue |
| retail_rfm_segments.csv | RFM segment | mart.v_retail_rfm_segments |
| retail_cohort_retention.csv | cohort month and month index | mart.v_retail_cohort_retention |

Retail data: Online Retail II, Daqing Chen, UCI Machine Learning Repository, licence CC BY 4.0
(https://archive.ics.uci.edu/dataset/502/online+retail+ii). Money is GBP. The last month (December 2011) is partial.
Auxen money is INR.
"""


def build_extracts(out_dir: Path = OUT_DIR) -> ExtractResult:
    result = ExtractResult()
    out_dir.mkdir(parents=True, exist_ok=True)
    with db.get_engine().connect() as conn:
        frames: dict[str, pd.DataFrame] = {}
        if not _exists(conn, "mart.fact_lead") or conn.execute(text("SELECT COUNT(*) FROM mart.fact_lead")).scalar() == 0:
            result.skipped.append("auxen (no leads in the warehouse)")
        else:
            frames |= auxen_frames(conn)
        if not _exists(conn, "mart.v_retail_kpis") or conn.execute(text("SELECT COUNT(*) FROM mart.fact_sales_line")).scalar() == 0:
            result.skipped.append("retail (not loaded)")
        else:
            frames |= retail_frames(conn)
    for name, frame in frames.items():
        frame.to_csv(out_dir / name, index=False, lineterminator="\n")
        result.written.append(name)
    (out_dir / "README.md").write_text(README.format(min_group=MIN_GROUP, other=OTHER), encoding="utf-8", newline="\n")
    return result


# ---------- privacy check (the extract half of test T-23) ----------

def check_extracts(out_dir: Path = OUT_DIR) -> list[str]:
    """Problems found in the extract folder. An empty list means every file passes."""
    problems = []
    files = sorted(out_dir.glob("*.csv")) if out_dir.exists() else []
    if not files:
        return [f"no CSV files in {out_dir}"]
    for path in files:
        if path.name not in FILES:
            problems.append(f"{path.name}: not a known extract file")
            continue
        with open(path, encoding="utf-8", newline="") as f:
            reader = csv.reader(f)
            header = next(reader, [])
            rows = list(reader)
        if header != FILES[path.name]:
            problems.append(f"{path.name}: columns {header} are not the expected {FILES[path.name]}")
        bad = [c for c in header if c.lower() in FORBIDDEN_COLUMNS]
        if bad:
            problems.append(f"{path.name}: forbidden column(s) {bad}")
        if len(rows) > MAX_ROWS:
            problems.append(f"{path.name}: {len(rows)} rows is too many for an aggregate (limit {MAX_ROWS})")
        for kind, pattern in PII_PATTERNS.items():
            for r, row in enumerate(rows, start=2):
                for cell in row:
                    if pattern.search(cell):
                        problems.append(f"{path.name} line {r}: looks like a {kind}")
                        break
        idx = {c: i for i, c in enumerate(header)}
        if path.name == "auxen_revenue_by_service.csv" and "projects" in idx:
            for r, row in enumerate(rows, start=2):
                if int(row[idx["projects"]]) < MIN_GROUP and row[idx["revenue_inr"]] != "":
                    problems.append(f"{path.name} line {r}: revenue shown for a group of fewer than {MIN_GROUP} projects")
        if path.name == "auxen_monthly_trend.csv" and "won" in idx:
            for r, row in enumerate(rows, start=2):
                if int(row[idx["won"]]) < MIN_GROUP and row[idx["cohort_revenue_inr"]] != "":
                    problems.append(f"{path.name} line {r}: revenue shown for a month with fewer than {MIN_GROUP} won deals")
    return problems


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] != "check":
        result = build_extracts()
        for name in result.written:
            print("written:", OUT_DIR / name)
        for s in result.skipped:
            print("SKIPPED:", s)
    problems = check_extracts()
    for p in problems:
        print("PROBLEM ", p)
    print("privacy check: " + ("PASS (aggregated only, no ids, no PII patterns, small groups handled)" if not problems else f"{len(problems)} problem(s)"))
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
