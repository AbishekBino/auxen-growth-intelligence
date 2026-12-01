"""The SQL portfolio (sql_portfolio/, 44 queries): reading, running and indexing it.

Every query block starts with comment lines (question, why it matters, expected output columns, and two lines
that YOU fill in after running on real data). This module reads those blocks, runs them, checks that each query
returns exactly the columns it promises, and writes sql_portfolio/README.md.

    python -m auxen_growth.analytics.portfolio run      run all queries and save a preview to data/processed/
    python -m auxen_growth.analytics.portfolio index    rebuild sql_portfolio/README.md
"""
import re
import sys
from pathlib import Path

from .. import db
from ..config import ROOT

PORTFOLIO_DIR = ROOT / "sql_portfolio"
README_PATH = PORTFOLIO_DIR / "README.md"
RESULTS_PATH = ROOT / "data" / "processed" / "sql_portfolio_results.md"
PORTED = ("Q10", "Q18", "Q22", "Q26", "Q29")
HEADER_RE = re.compile(r"^--\s*(Q\d\d)\s*\|\s*Track:\s*(.+?)\s*\|\s*Techniques:\s*(.+?)\s*$")
FIELDS = {"question": "Business question", "why": "Why it matters", "columns": "Expected output columns",
          "interpretation": "Interpretation (written after running)",
          "recommendation": "Recommendation (written after running)"}


class PortfolioError(Exception):
    """A portfolio file is malformed. The message names the query."""


def parse_blocks(path: str | Path) -> list[dict]:
    """Split one portfolio file into query blocks."""
    path = Path(path)
    blocks, current = [], None
    for line in path.read_text(encoding="utf-8").splitlines():
        m = HEADER_RE.match(line)
        if m:
            current = {"id": m.group(1), "track": m.group(2), "techniques": m.group(3), "file": path.name,
                       "headers": {}, "sql_lines": []}
            blocks.append(current)
            continue
        if current is None:
            continue
        if line.startswith("--"):
            body = line[2:].strip()
            for key, label in FIELDS.items():
                if body.startswith(label + ":"):
                    current["headers"][key] = body[len(label) + 1:].strip()
        else:
            current["sql_lines"].append(line)
    for b in blocks:
        b["sql"] = "\n".join(b.pop("sql_lines")).strip().rstrip(";").strip()
        missing = [k for k in FIELDS if k not in b["headers"]]
        if missing:
            raise PortfolioError(f"{b['id']} in {b['file']} is missing header(s): {', '.join(FIELDS[k] for k in missing)}")
        b["columns"] = [c.strip() for c in b["headers"]["columns"].split(",")]
        b["question"] = b["headers"]["question"]
    return blocks


def load_all(directory: str | Path = PORTFOLIO_DIR) -> list[dict]:
    files = sorted(Path(directory).glob("[0-9][0-9]_*.sql"))
    blocks = [b for f in files for b in parse_blocks(f)]
    ids = [b["id"] for b in blocks]
    dupes = sorted({i for i in ids if ids.count(i) > 1})
    if dupes:
        raise PortfolioError(f"duplicate query ids: {dupes}")
    return blocks


def run_query(block: dict):
    """Run one query. Returns (column_names, rows)."""
    with db.get_engine().connect() as conn:
        result = conn.exec_driver_sql(block["sql"])
        return list(result.keys()), result.all()


def check_all(blocks: list[dict]) -> list[dict]:
    """Run every query. For each: did it run, how many rows, and do the columns match the promise?"""
    out = []
    for b in blocks:
        entry = {"id": b["id"], "file": b["file"], "ok": False, "rows": 0, "problem": "", "columns": [], "preview": []}
        try:
            cols, rows = run_query(b)
            entry.update(columns=cols, rows=len(rows), preview=rows[:5])
            if cols != b["columns"]:
                entry["problem"] = f"columns are {cols} but the header promises {b['columns']}"
            else:
                entry["ok"] = True
        except Exception as exc:   # report the failing query instead of stopping at the first one
            entry["problem"] = f"{type(exc).__name__}: {str(exc).splitlines()[0][:200]}"
        out.append(entry)
    return out


def render_results(blocks: list[dict], results: list[dict]) -> str:
    by_id = {b["id"]: b for b in blocks}
    lines = ["# SQL portfolio: results preview (local file, not for Git)", "",
             "Read each result, then write your interpretation and recommendation in the matching SQL file.", ""]
    for r in results:
        b = by_id[r["id"]]
        lines += [f"## {r['id']}: {b['question']}", "",
                  f"File: `{r['file']}`. Rows: {r['rows']}. " + ("OK" if r["ok"] else f"**PROBLEM: {r['problem']}**"), ""]
        if r["preview"]:
            lines += ["| " + " | ".join(r["columns"]) + " |", "|" + "---|" * len(r["columns"])]
            lines += ["| " + " | ".join(str(v) for v in row) + " |" for row in r["preview"]]
            lines.append("")
    return "\n".join(lines) + "\n"


def render_index(blocks: list[dict]) -> str:
    lines = [
        "# SQL portfolio", "",
        "44 documented queries in 10 files, written for PostgreSQL. Each query starts with its business question, why it matters, "
        "and the columns it returns, followed by two lines (interpretation and recommendation) that are written only after the "
        "query has been run on real data.", "",
        "Run everything with `python -m auxen_growth.analytics.portfolio run`.", "",
        "| Query | File | Business question | Track | Techniques |", "|---|---|---|---|---|"]
    for b in blocks:
        lines.append(f"| {b['id']} | `{b['file']}` | {b['question']} | {b['track']} | {b['techniques']} |")
    lines += [
        "", "## Ports to other databases", "",
        f"Queries {', '.join(PORTED)} are translated in `mysql/` and `sqlserver/`.", "",
        "| Dialect | Status |", "|---|---|",
        "| MySQL 8 | Executed in the Docker `ports` profile; results compared with PostgreSQL (`python scripts/run_mysql_ports.py`) |",
        "| SQL Server | Syntax-ported, not executed (no SQL Server container was run) |", "",
        "Main differences: `date_trunc` becomes `DATE_SUB(...)` (MySQL) or `DATEFROMPARTS` (SQL Server); `COUNT(*) FILTER (WHERE ...)` "
        "becomes `SUM(CASE WHEN ... THEN 1 ELSE 0 END)`; `x::numeric` becomes `CAST(x AS DECIMAL)`; and PostgreSQL schema names "
        "(`mart.fact_lead`) are dropped in MySQL.", ""]
    return "\n".join(lines)


def main(argv=None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args == ["index"]:
        README_PATH.write_text(render_index(load_all()), encoding="utf-8")
        print(f"wrote {README_PATH}")
        return 0
    if args == ["run"]:
        blocks = load_all()
        results = check_all(blocks)
        RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
        RESULTS_PATH.write_text(render_results(blocks, results), encoding="utf-8")
        for r in results:
            print(f"{r['id']}  {'ok     ' if r['ok'] else 'PROBLEM'}  {r['rows']:>6} rows  {r['file']}" + ("" if r["ok"] else f"  {r['problem']}"))
        bad = [r for r in results if not r["ok"]]
        print(f"\n{len(results) - len(bad)} of {len(results)} queries ran and returned the promised columns. Preview: {RESULTS_PATH}")
        return 1 if bad else 0
    print("usage: python -m auxen_growth.analytics.portfolio run | index")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
