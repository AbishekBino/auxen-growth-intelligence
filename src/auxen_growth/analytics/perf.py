"""Performance study on the retail data (blueprint 8.5, test T-20).

For each case in sql/perf/perf_cases.sql the script measures the query with EXPLAIN (ANALYZE, BUFFERS), five times
WITHOUT the retail indexes and five times WITH them, then compares the plain monthly-revenue view with its
materialised copy. It writes docs/performance_report.md. The numbers are whatever your computer measured:
nothing in the report is written in advance.

Run:  python scripts/perf_benchmark.py     (or: python -m auxen_growth.analytics.perf --runs 5)
"""
import argparse
import calendar
import re
import statistics
import time
from datetime import datetime
from pathlib import Path

from sqlalchemy import text

from .. import db
from ..config import ROOT

CASES_PATH = ROOT / "sql" / "perf" / "perf_cases.sql"
REPORT_PATH = ROOT / "docs" / "performance_report.md"
RETAIL_INDEX_SQL = ROOT / "sql" / "11a_indexes_retail.sql"
RETAIL_INDEXES = ("ix_sales_customer", "ix_sales_product", "ix_sales_date", "ix_sales_invoice")
MATVIEW = "mart.mv_retail_monthly_revenue"
PLAIN_VIEW = "mart.v_retail_monthly_revenue"
TOO_FAST_MS = 5.0       # below this, differences are noise
PLAN_LINES = 30


class PerfError(Exception):
    """The benchmark cannot run. The message says what to do."""


# ---------- reading the cases ----------

def parse_cases(sql_text: str) -> list[dict]:
    """Split perf_cases.sql into cases. Comment lines are dropped; what remains is the query."""
    cases, current = [], None
    for line in sql_text.splitlines():
        m = re.match(r"^--\s*@case\s+(\S+)\s*\|\s*(.+?)\s*\|\s*(.+?)\s*$", line)
        if m:
            current = {"id": m.group(1), "title": m.group(2), "why": m.group(3), "lines": []}
            cases.append(current)
        elif current is not None and not line.strip().startswith("--"):
            current["lines"].append(line)
    for c in cases:
        c["sql"] = "\n".join(c.pop("lines")).strip().rstrip(";")
    return cases


def choose_params(conn) -> dict:
    """Pick real values from your data for the lookup cases."""
    customer = conn.execute(text(
        "SELECT customer_key FROM mart.fact_sales_line WHERE customer_key IS NOT NULL "
        "GROUP BY customer_key ORDER BY COUNT(*) DESC, customer_key "
        "OFFSET (SELECT COUNT(DISTINCT customer_key) / 10 FROM mart.fact_sales_line) LIMIT 1")).scalar()
    middle = conn.execute(text(
        "SELECT percentile_disc(0.5) WITHIN GROUP (ORDER BY date_key) FROM mart.fact_sales_line "
        "WHERE date_key IS NOT NULL")).scalar()
    invoice = conn.execute(text(
        "SELECT invoice_no FROM mart.fact_invoice ORDER BY invoice_no "
        "OFFSET (SELECT COUNT(*) / 2 FROM mart.fact_invoice) LIMIT 1")).scalar()
    if customer is None or middle is None or invoice is None:
        raise PerfError("The retail tables are empty, so there is nothing to time.")
    year, month = divmod(middle // 100, 100)
    last_day = calendar.monthrange(year, month)[1]
    return {"{{CUSTOMER_KEY}}": str(int(customer)), "{{DATE_FROM}}": f"{year:04d}{month:02d}01",
            "{{DATE_TO}}": f"{year:04d}{month:02d}{last_day:02d}", "{{INVOICE_NO}}": str(invoice).replace("'", "")}


# ---------- measuring ----------

def summarise_plan(explain_json) -> dict:
    """Pull the useful facts out of an EXPLAIN (ANALYZE, FORMAT JSON) result."""
    top = explain_json[0]
    node_types, index_names = [], []

    def walk(node):
        node_types.append(node["Node Type"])
        if "Index Name" in node:
            index_names.append(node["Index Name"])
        for child in node.get("Plans", []):
            walk(child)

    walk(top["Plan"])
    unique = list(dict.fromkeys(node_types))
    plan = top["Plan"]
    return {"ms": float(top["Execution Time"]), "nodes": unique, "indexes": sorted(set(index_names)),
            "hit": int(plan.get("Shared Hit Blocks", 0)), "read": int(plan.get("Shared Read Blocks", 0))}


def time_case(conn, sql: str, runs: int) -> dict:
    """One warm-up run (not counted), then `runs` timed runs. Also keeps one readable text plan."""
    explain = "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) "
    conn.exec_driver_sql(explain + sql).scalar()
    summaries = [summarise_plan(conn.exec_driver_sql(explain + sql).scalar()) for _ in range(runs)]
    times = [s["ms"] for s in summaries]
    plan_rows = conn.exec_driver_sql("EXPLAIN (ANALYZE, BUFFERS) " + sql).all()
    last = summaries[-1]
    return {"times": times, "median": statistics.median(times), "best": min(times), "nodes": last["nodes"],
            "indexes": last["indexes"], "hit": last["hit"], "read": last["read"],
            "plan_text": [r[0] for r in plan_rows][:PLAN_LINES], "plan_truncated": len(plan_rows) > PLAN_LINES}


def verdict(before_ms: float, after_ms: float) -> str:
    if before_ms < TOO_FAST_MS and after_ms < TOO_FAST_MS:
        return f"too fast to tell (both under {TOO_FAST_MS:g} ms)"
    ratio = before_ms / after_ms if after_ms > 0 else float("inf")
    if ratio >= 1000:
        return "over 1,000x faster"
    if ratio >= 1.5:
        return f"{ratio:.1f}x faster"
    if ratio <= 1 / 1.5:
        return f"{1 / ratio:.1f}x slower"
    return "no meaningful change"


def _drop_retail_indexes(conn) -> None:
    for name in RETAIL_INDEXES:
        conn.exec_driver_sql(f"DROP INDEX IF EXISTS mart.{name}")


def _measure_all(engine, cases: list[dict], params: dict, runs: int) -> dict:
    results = {}
    with engine.connect() as conn:
        conn.exec_driver_sql("SET statement_timeout = '10min'")
        for c in cases:
            sql = c["sql"]
            for marker, value in params.items():
                sql = sql.replace(marker, value)
            results[c["id"]] = time_case(conn, sql, runs)
            conn.rollback()
    return results


# ---------- the benchmark ----------

def run_benchmark(runs: int = 5, report_path: Path | str = REPORT_PATH, cases_path: Path | str = CASES_PATH) -> dict:
    engine = db.get_engine()
    with engine.connect() as conn:
        if not conn.execute(text("SELECT to_regclass('mart.fact_sales_line') IS NOT NULL AND "
                                 f"to_regclass('{MATVIEW}') IS NOT NULL")).scalar():
            raise PerfError("The retail marts are missing. Run ingest-retail and build-marts first.")
        params = choose_params(conn)
        meta = {
            "version": conn.execute(text("SHOW server_version")).scalar(),
            "lines": conn.execute(text("SELECT count(*) FROM mart.fact_sales_line")).scalar(),
            "customers": conn.execute(text("SELECT count(*) FROM mart.dim_customer")).scalar(),
        }
    cases = parse_cases(Path(cases_path).read_text(encoding="utf-8"))
    if not cases:
        raise PerfError(f"No cases found in {cases_path}")

    try:
        with engine.begin() as conn:
            _drop_retail_indexes(conn)
        before = _measure_all(engine, cases, params, runs)
    finally:
        db.run_sql_file(RETAIL_INDEX_SQL)          # always leave the indexes in place
    after = _measure_all(engine, cases, params, runs)

    with engine.connect() as conn:
        conn.exec_driver_sql("SET statement_timeout = '10min'")
        plain = time_case(conn, f"SELECT * FROM {PLAIN_VIEW}", runs)
        stored = time_case(conn, f"SELECT * FROM {MATVIEW}", runs)
        conn.rollback()
    with engine.begin() as conn:   # wall-clock time of one refresh (EXPLAIN cannot time REFRESH)
        started = time.perf_counter()
        conn.exec_driver_sql(f"REFRESH MATERIALIZED VIEW {MATVIEW}")
        refresh_ms = (time.perf_counter() - started) * 1000

    result = {"cases": cases, "before": before, "after": after, "params": params, "runs": runs, "meta": meta,
              "matview": {"plain": plain, "stored": stored, "refresh_ms": refresh_ms}}
    Path(report_path).parent.mkdir(parents=True, exist_ok=True)
    Path(report_path).write_text(render_report(result), encoding="utf-8")
    return result


# ---------- the report ----------

def _fmt(ms: float) -> str:
    return f"{ms:,.3f}" if ms < 1 else f"{ms:,.1f}"


def render_report(r: dict) -> str:
    meta, runs = r["meta"], r["runs"]
    lines = [
        "# Performance report (retail data)", "",
        f"Generated {datetime.now():%d %b %Y %H:%M} by `scripts/perf_benchmark.py`. PostgreSQL {meta['version']}. "
        f"Table `mart.fact_sales_line`: {meta['lines']:,} lines, {meta['customers']:,} customers.",
        f"Each case ran once to warm up (not counted), then {runs} times; the table shows the **median** time in "
        "milliseconds (ms). Times are for a warm cache on this computer, so they are not general benchmarks.",
        "", "## How to read this", "",
        "- **Seq Scan** means the database read the whole table. **Index Scan / Bitmap Index Scan** means it used an index "
        "(like the index at the back of a book) to jump to the few rows it needed.",
        "- An index helps when a query needs a **small part** of a table. It usually does not help a query that must read "
        "**most** of the table, so a case showing no change is a normal and honest result.",
        "- Primary keys always exist, so joins to the small dimension tables are fast in both phases.",
        "", "## Before and after the retail indexes", "",
        "| Case | Before (ms) | After (ms) | Change | Plan before | Plan after |", "|---|---|---|---|---|---|",
    ]
    for c in r["cases"]:
        b, a = r["before"][c["id"]], r["after"][c["id"]]
        lines.append(f"| {c['id']} {c['title']} | {_fmt(b['median'])} | {_fmt(a['median'])} | "
                     f"{verdict(b['median'], a['median'])} | {', '.join(b['nodes'][:4])} | {', '.join(a['nodes'][:4])} |")
    lines += ["", "Indexes used after creation: " + "; ".join(
        f"{c['id']}: {', '.join(r['after'][c['id']]['indexes']) or 'none'}" for c in r["cases"]), ""]
    helped = [c for c in r["cases"] if verdict(r["before"][c["id"]]["median"], r["after"][c["id"]]["median"]).endswith("faster")]
    same = [c for c in r["cases"] if "no meaningful" in verdict(r["before"][c["id"]]["median"], r["after"][c["id"]]["median"])
            or "too fast" in verdict(r["before"][c["id"]]["median"], r["after"][c["id"]]["median"])]
    lines += ["## What this run shows", "",
              f"- Faster with indexes: {', '.join(c['id'] for c in helped) or 'none'}.",
              f"- No meaningful change: {', '.join(c['id'] for c in same) or 'none'}.", ""]
    plain, stored = r["matview"]["plain"], r["matview"]["stored"]
    lines += [
        "## Plain view versus materialised view (monthly revenue)", "",
        "| Version | Median (ms) | Plan |", "|---|---|---|",
        f"| Plain view `{PLAIN_VIEW}` | {_fmt(plain['median'])} | {', '.join(plain['nodes'][:4])} |",
        f"| Materialised view `{MATVIEW}` | {_fmt(stored['median'])} | {', '.join(stored['nodes'][:4])} |",
        "", f"Change: {verdict(plain['median'], stored['median'])}. Refreshing the stored copy took "
        f"{_fmt(r['matview']['refresh_ms'])} ms (the price paid once per build). The stored copy is only as fresh as the "
        "last `build-marts` run.", "", "## Plans in detail", "",
    ]
    for c in r["cases"]:
        lines += [f"### {c['id']} {c['title']}", "", f"{c['why']}.", "", "Before (no retail indexes):", "```"]
        lines += r["before"][c["id"]]["plan_text"] + (["..."] if r["before"][c["id"]]["plan_truncated"] else [])
        lines += ["```", "", "After (with indexes):", "```"]
        lines += r["after"][c["id"]]["plan_text"] + (["..."] if r["after"][c["id"]]["plan_truncated"] else [])
        lines += ["```", ""]
    best = max(r["cases"], key=lambda c: r["before"][c["id"]]["median"] / max(r["after"][c["id"]]["median"], 0.001))
    bb, aa = r["before"][best["id"]]["median"], r["after"][best["id"]]["median"]
    analytic = [c["id"] for c in helped if c["id"] in ("P1", "P2", "P3")]
    lines += ["## A resume line you can defend (only if these numbers are still true when you apply)", "",
              "Careful: indexes made " + (", ".join(analytic) if analytic else "none") + " of the three analytical cases (P1 to P3) "
              "faster in this run. Do not write that indexes tuned the analytical queries unless the table above shows it.", "",
              f"Tuned analytical SQL on {meta['lines']:,} retail lines; the best case ({best['title']}) went from "
              f"{_fmt(bb)} ms to {_fmt(aa)} ms ({verdict(bb, aa)}) after adding indexes, and the monthly revenue query "
              f"went from {_fmt(plain['median'])} ms to {_fmt(stored['median'])} ms with a materialised view."]
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m auxen_growth.analytics.perf")
    parser.add_argument("--runs", type=int, default=5, help="timed runs per case (default 5)")
    args = parser.parse_args(argv)
    try:
        result = run_benchmark(runs=args.runs)
    except PerfError as exc:
        print(f"Cannot run: {exc}")
        return 1
    print(f"Report written to {REPORT_PATH}")
    for c in result["cases"]:
        b, a = result["before"][c["id"]]["median"], result["after"][c["id"]]["median"]
        print(f"{c['id']:3} {c['title']:36} {_fmt(b):>10} ms -> {_fmt(a):>10} ms  {verdict(b, a)}")
    mv = result["matview"]
    print(f"MV  plain view vs materialised view   {_fmt(mv['plain']['median']):>10} ms -> {_fmt(mv['stored']['median']):>10} ms  "
          f"{verdict(mv['plain']['median'], mv['stored']['median'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
