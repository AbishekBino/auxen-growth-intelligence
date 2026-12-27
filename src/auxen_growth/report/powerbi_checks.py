"""Checks for the Power BI files (Stage 16): measures.dax is valid against the warehouse, and the report's numbers match SQL.

    python -m auxen_growth.report.powerbi_checks expected            # the SQL numbers every Power BI card should show
    python -m auxen_growth.report.powerbi_checks compare FILE.csv    # compare the CSV exported from Power BI with SQL (R-08)
    python -m auxen_growth.report.powerbi_checks dax                 # check measures.dax: names, tables, columns

Put the word retail first to check the Retail report instead (dashboard/powerbi_retail):
    python -m auxen_growth.report.powerbi_checks retail expected | dax | compare FILE.csv

The owner builds the .pbix. This module never opens it; it checks the text (DAX) and the numbers the owner exports.
"""
import csv
import logging
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import text

from .. import db
from ..config import ROOT
from . import snapshot

log = logging.getLogger("auxen_growth")

AUXEN_DIR = ROOT / "dashboard" / "powerbi_auxen"
RETAIL_DIR = ROOT / "dashboard" / "powerbi_retail"
SCOPE_DIRS = {"auxen": AUXEN_DIR, "retail": RETAIL_DIR}
# Retail repeat customers: customers with 2 or more non-return invoices, out of customers with at least 1 (the KPI dictionary definition).
REPEAT_SQL = """
WITH per AS (
  SELECT customer_key, COUNT(DISTINCT invoice_no) AS invoices
  FROM mart.fact_sales_line WHERE NOT is_return AND customer_key IS NOT NULL GROUP BY customer_key
)
SELECT COUNT(*) AS customers, COUNT(*) FILTER (WHERE invoices >= 2) AS repeaters FROM per
"""
TOLERANCE = 0.05                      # largest difference that still counts as a match (rounding)
COLUMN_REF = re.compile(r"\b((?:fact|dim)_\w+|v_\w+|forecast_chart|backtest_metrics)\[(\w+)\]")
MEASURE_REF = re.compile(r"(?<![\w\]])\[([^\]]+)\]")


@dataclass
class DaxCheck:
    measures: list[str]
    problems: list[str]


def parse_measures(dax_text: str) -> dict[str, str]:
    """{measure name: expression}. A block starts with 'Name = expression' and ends at the next blank line; '--' lines are comments."""
    out = {}
    for block in re.split(r"\n\s*\n", dax_text):
        lines = [ln for ln in block.splitlines() if ln.strip() and not ln.strip().startswith("--")]
        if not lines:
            continue
        head = re.match(r"^([^=\n]+?) = (.*)$", lines[0])
        if not head:
            continue
        out[head.group(1).strip()] = " ".join([head.group(2)] + [ln.strip() for ln in lines[1:]])
    return out


def warehouse_columns(scope: str = "auxen") -> dict[str, set[str]]:
    """Tables and columns a measure may use. For retail this also includes the two CSV files of the forecast page."""
    with db.get_engine().connect() as conn:
        rows = conn.execute(text("SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = 'mart'")).all()
    out: dict[str, set[str]] = {}
    for table, column in rows:
        out.setdefault(table, set()).add(column)
    if scope == "retail":
        from . import powerbi_forecast as pf
        out["forecast_chart"] = set(pf.CHART_COLUMNS)
        out["backtest_metrics"] = set(pf.METRIC_COLUMNS)
    return out


def check_dax(dax_text: str, columns: dict[str, set[str]], extra_measures: tuple[str, ...] = ()) -> DaxCheck:
    """Every table[column] must exist in the warehouse, every [Measure] must be defined, and measure names must be unique."""
    problems = []
    measures = parse_measures(dax_text)
    names = re.findall(r"^([^=\n-][^=\n]*?) = ", dax_text, re.M)
    for name in {n.strip() for n in names if names.count(n) > 1}:
        problems.append(f"measure defined twice: {name}")
    for name, expr in measures.items():
        for table, column in COLUMN_REF.findall(expr):
            if table not in columns:
                problems.append(f"{name}: table {table} is not in the warehouse")
            elif column not in columns[table]:
                problems.append(f"{name}: column {table}[{column}] does not exist")
        for ref in MEASURE_REF.findall(re.sub(COLUMN_REF, "", expr)):
            if ref not in measures and ref not in extra_measures:
                problems.append(f"{name}: [{ref}] is not a defined measure")
    return DaxCheck(list(measures), list(dict.fromkeys(problems)))


def expected_values(scope: str = "auxen") -> dict[str, tuple]:
    """{kpi: (value, n)} straight from the warehouse, the numbers a Power BI card should show. Same SQL as the snapshot step."""
    if scope not in SCOPE_DIRS:
        raise ValueError(f"scope {scope!r} is not known")
    needed = "mart.fact_lead" if scope == "auxen" else "mart.v_retail_kpis"
    with db.get_engine().connect() as conn:
        if conn.execute(text("SELECT to_regclass(:n)"), {"n": needed}).scalar() is None:
            raise RuntimeError("the warehouse is not built" + ("" if scope == "auxen" else " or the retail file is not loaded")
                               + "; run build-marts first")
        if scope == "auxen":
            row = conn.execute(text(snapshot.AUXEN_SQL)).mappings().one()
            return {k: (v, n) for k, v, n in snapshot.auxen_rows(row)}
        row = conn.execute(text(snapshot.RETAIL_SQL)).mappings().one()
        rep = conn.execute(text(REPEAT_SQL)).mappings().one()
    out = {k: (v, n) for k, v, n in snapshot.retail_rows(row)}
    out["repeat_customer_rate_pct"] = (snapshot._pct(rep["repeaters"], rep["customers"]), rep["customers"])
    return out


def compare(csv_path: Path, expected: dict[str, tuple]) -> list[tuple[str, object, object, str]]:
    """(kpi, sql value, power bi value, status) for every KPI in the Power BI export."""
    with open(csv_path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        fields = {k.lower().strip(): k for k in (reader.fieldnames or [])}
        if "kpi" not in fields or "value" not in fields:
            raise ValueError("the file needs the columns 'kpi' and 'value' (see BUILD_GUIDE.md section 9)")
        exported = {r[fields["kpi"]].strip(): r[fields["value"]].strip() for r in reader if r[fields["kpi"]].strip()}
    results = []
    for kpi, raw in exported.items():
        if kpi not in expected:
            results.append((kpi, None, raw, "not a known KPI"))
            continue
        sql = expected[kpi][0]
        if sql is None:
            results.append((kpi, None, raw or None, "OK (no data in either)" if raw in ("", "n/a") else "DIFF"))
            continue
        if raw in ("", "n/a"):
            results.append((kpi, float(sql), None, "Power BI value missing"))
            continue
        try:
            diff = abs(float(raw.replace(",", "")) - float(sql))
        except ValueError:
            results.append((kpi, float(sql), raw, "not a number"))
            continue
        results.append((kpi, float(sql), float(raw.replace(",", "")), "OK" if diff <= TOLERANCE else "DIFF"))
    return results


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    argv = list(sys.argv[1:] if argv is None else argv)
    scope = "auxen"
    if argv and argv[0] in SCOPE_DIRS:
        scope = argv.pop(0)
    folder = SCOPE_DIRS[scope]
    command = argv[0] if argv else "expected"
    if command == "dax":
        result = check_dax((folder / "measures.dax").read_text(encoding="utf-8"), warehouse_columns(scope))
        for p in result.problems:
            print("PROBLEM ", p)
        print(f"{len(result.measures)} measure(s) checked, {len(result.problems)} problem(s)")
        return 1 if result.problems else 0
    values = expected_values(scope)
    if command == "expected":
        print(f"{'kpi':28} {'sql value':>14} {'n':>8}")
        for kpi, (value, n) in values.items():
            print(f"{kpi:28} {'n/a' if value is None else value:>14} {n:>8}")
        out = folder / "expected_values.csv"
        with open(out, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f, lineterminator="\n")
            w.writerow(["kpi", "value", "n"])
            for kpi, (value, n) in values.items():
                w.writerow([kpi, "" if value is None else value, n])
        print(f"written: {out}")
        return 0
    if command == "compare" and len(argv) > 1:
        results = compare(Path(argv[1]), values)
        for kpi, sql, pbi, status in results:
            print(f"{status:24} {kpi:26} sql={sql}  power_bi={pbi}")
        bad = [r for r in results if not r[3].startswith("OK")]
        print(f"{len(results) - len(bad)} of {len(results)} match" + ("" if not bad else f"; {len(bad)} need a look"))
        return 1 if bad else 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
