"""Load the retail file (UCI Online Retail II) into raw.retail_transactions and build the cleaned staging table.

Raw keeps EVERY line of the file. Nothing is deleted there. The staging table labels each line instead
(sale, return, or excluded_*), and every issue is counted in ops.cleaning_log.
The whole load is ONE transaction: if anything fails, the previous data stays exactly as it was.
"""
import logging
import math
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import pandas as pd
import yaml
from sqlalchemy import text

from .. import db
from ..config import ROOT
from .auxen_files import file_sha256

log = logging.getLogger("auxen_growth")

RETAIL_DIR = ROOT / "data" / "raw" / "retail"
COLUMNS_PATH = ROOT / "config" / "retail_columns.yaml"
STAGING_SQL = ROOT / "sql" / "03a_stg_retail_lines.sql"
PROFILE_PATH = ROOT / "docs" / "retail_profile.md"

STANDARD = ["invoice_no", "stock_code", "description", "quantity", "invoice_ts", "unit_price", "customer_id", "country"]
RAW_COLUMNS = STANDARD + ["source_sheet", "source_file"]
CLASSES = ("excluded_duplicate", "excluded_non_product", "excluded_invalid_price", "return", "sale")
DUP_KEYS = "invoice_no, stock_code, description, quantity, invoice_ts, unit_price, customer_id, country"


class RetailFileError(Exception):
    """The retail file cannot be used. The message is written for the owner to read."""


@dataclass
class RetailResult:
    status: str  # loaded | skipped
    message: str
    counts: dict | None = None


# ---------- reading ----------

def find_retail_file(directory: str | Path = RETAIL_DIR) -> Path | None:
    folder = Path(directory)
    if not folder.exists():
        return None
    files = sorted(p for p in folder.iterdir() if p.suffix.lower() in (".xlsx", ".csv") and not p.name.startswith("~$"))
    if not files:
        return None
    if len(files) > 1:
        raise RetailFileError(f"{folder} holds {len(files)} files ({', '.join(p.name for p in files)}). Keep only one.")
    return files[0]


def load_column_config(path: str | Path = COLUMNS_PATH) -> dict:
    cfg = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    missing = [c for c in STANDARD if c not in cfg.get("columns", {})]
    if missing:
        raise RetailFileError(f"config/retail_columns.yaml has no entry for: {', '.join(missing)}")
    return cfg


def _pick_columns(df: pd.DataFrame, sheet: str, cfg: dict) -> pd.DataFrame:
    """Find the file's header for each standard field and return the 8 fields under standard names."""
    headers = {str(c).strip().lower(): c for c in df.columns}
    out = {}
    for field in STANDARD:
        aliases = cfg["columns"][field]
        found = next((headers[a.strip().lower()] for a in aliases if a.strip().lower() in headers), None)
        if found is None:
            raise RetailFileError(
                f"Sheet '{sheet}': no column for {field} (looked for: {', '.join(aliases)}). "
                f"Columns in the file: {', '.join(str(c) for c in df.columns)}. Edit config/retail_columns.yaml."
            )
        out[field] = df[found]
    return pd.DataFrame(out)


def iter_retail_sheets(path: str | Path, cfg: dict):
    """Yield (sheet_name, DataFrame) one sheet at a time, so only one sheet is in memory."""
    path = Path(path)
    if path.suffix.lower() == ".csv":
        try:
            df = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
        except UnicodeDecodeError:
            raise RetailFileError(f"{path.name}: not saved as UTF-8.") from None
        yield "csv", _pick_columns(df, "csv", cfg)
        return
    book = pd.ExcelFile(path, engine="openpyxl")
    log.info("%s: sheets found: %s", path.name, ", ".join(book.sheet_names))
    for name in book.sheet_names:
        df = pd.read_excel(book, sheet_name=name, dtype=object)
        log.info("sheet '%s': %d rows, columns: %s", name, len(df), ", ".join(str(c) for c in df.columns))
        yield name, _pick_columns(df, name, cfg)


# ---------- cleaning one sheet (types only; no rows are removed) ----------

def _missing(v) -> bool:
    return v is None or v is pd.NA or v is pd.NaT or (isinstance(v, float) and math.isnan(v))


def _one_text(v):
    if _missing(v):
        return None
    if isinstance(v, float) and v.is_integer():
        v = int(v)  # 13085.0 -> 13085
    s = str(v).strip()
    return s or None


def _text(series: pd.Series) -> pd.Series:
    # plain Python loops on purpose: pandas string columns can keep a missing value as NaN
    return pd.Series([_one_text(v) for v in series.tolist()], index=series.index, dtype=object)


def _numbers(series: pd.Series, integer: bool, max_abs: float):
    """Return (values as Python numbers or None, how many non-empty cells could not be read)."""
    values, bad = [], 0
    for v in series.tolist():
        if _missing(v) or str(v).strip() == "":
            values.append(None)
            continue
        try:
            if isinstance(v, str) and "_" in v:
                raise ValueError("underscore")
            n = float(v)
            if math.isnan(n) or math.isinf(n) or abs(n) >= max_abs or (integer and n != int(n)):
                raise ValueError("unusable")
        except (TypeError, ValueError):
            values.append(None)
            bad += 1
            continue
        values.append(int(n) if integer else round(n, 4))
    return pd.Series(values, index=series.index, dtype=object), bad


def _timestamps(series: pd.Series, fmt: str | None):
    """Excel dates arrive as real dates. Text dates are read with one explicit format (never guessed)."""
    values = [None] * len(series)
    text_pos, text_vals = [], []
    for i, v in enumerate(series.tolist()):
        if _missing(v):
            continue
        if isinstance(v, datetime):
            values[i] = v.to_pydatetime() if hasattr(v, "to_pydatetime") else v
        elif str(v).strip():
            text_pos.append(i)
            text_vals.append(str(v).strip())
    if text_vals:
        parsed = pd.to_datetime(pd.Series(text_vals), format=fmt or "ISO8601", errors="coerce")
        for i, v in zip(text_pos, parsed):
            values[i] = None if pd.isna(v) else v.to_pydatetime()
    bad = sum(1 for i in text_pos if values[i] is None)
    return pd.Series(values, index=series.index, dtype=object), bad


def clean_sheet(df: pd.DataFrame, sheet: str, cfg: dict):
    """Return (rows ready for COPY, unreadable-value counts). Every input line stays."""
    cols = {f: _text(df[f]) for f in ("invoice_no", "stock_code", "description", "customer_id", "country")}
    if cols["invoice_no"].isna().any():
        raise RetailFileError(f"Sheet '{sheet}': {int(cols['invoice_no'].isna().sum())} line(s) have no invoice number.")
    cols["quantity"], bad_q = _numbers(df["quantity"], integer=True, max_abs=2_147_483_647)
    cols["unit_price"], bad_p = _numbers(df["unit_price"], integer=False, max_abs=1e8)
    cols["invoice_ts"], bad_t = _timestamps(df["invoice_ts"], cfg.get("invoice_ts_format"))
    ordered = [cols[f].tolist() for f in STANDARD]
    rows = list(zip(*ordered, [sheet] * len(df)))
    return rows, {"quantity": bad_q, "unit_price": bad_p, "invoice_ts": bad_t}


# ---------- loading ----------

def _copy_rows(conn, rows: list, file_name: str) -> None:
    raw = conn.connection.driver_connection  # the psycopg connection inside the same transaction
    with raw.cursor() as cur:
        with cur.copy(f"COPY raw.retail_transactions ({', '.join(RAW_COLUMNS)}) FROM STDIN") as copy:
            for row in rows:
                copy.write_row((*row, file_name))


def build_staging(conn) -> None:
    conn.connection.driver_connection.execute(STAGING_SQL.read_text(encoding="utf-8"))  # several statements, one go


def _measure(conn) -> dict:
    row = conn.execute(text(
        "SELECT count(*) AS total, "
        "count(*) FILTER (WHERE line_class = 'excluded_duplicate') AS dup, "
        "count(*) FILTER (WHERE line_class = 'excluded_non_product') AS nonprod, "
        "count(*) FILTER (WHERE line_class = 'excluded_invalid_price') AS badprice, "
        "count(*) FILTER (WHERE line_class = 'return') AS returns, "
        "count(*) FILTER (WHERE line_class = 'sale') AS sales, "
        "count(*) FILTER (WHERE line_class IN ('sale','return') AND NOT has_customer) AS nocust, "
        "count(*) FILTER (WHERE line_class = 'sale' AND quantity < 0) AS negqty "
        "FROM staging.stg_retail_lines"
    )).mappings().one()
    m = dict(row)
    m["cross_sheet_dup"] = conn.execute(text(
        f"SELECT count(*) FROM (SELECT source_sheet, "
        f"first_value(source_sheet) OVER (PARTITION BY {DUP_KEYS} ORDER BY line_id) AS first_sheet, "
        f"row_number() OVER (PARTITION BY {DUP_KEYS} ORDER BY line_id) AS occ "
        f"FROM raw.retail_transactions) x WHERE occ > 1 AND source_sheet <> first_sheet"
    )).scalar_one()
    m["top_non_product"] = conn.execute(text(
        "SELECT string_agg(code || ' (' || CAST(n AS text) || ')', ', ' ORDER BY n DESC, code) FROM ("
        "SELECT coalesce(stock_code, 'NULL') AS code, count(*) AS n FROM staging.stg_retail_lines "
        "WHERE line_class = 'excluded_non_product' GROUP BY 1 ORDER BY n DESC, code LIMIT 10) t"
    )).scalar_one() or "none"
    return m


def _write_cleaning_log(conn, run_id: int, m: dict, parse_issues: dict) -> None:
    total = m["total"]
    after_dup = total - m["dup"]
    after_nonprod = after_dup - m["nonprod"]
    after_price = after_nonprod - m["badprice"]
    entries = [
        ("exact duplicate lines (identical on all 8 source columns)", m["dup"],
         "excluded_duplicate: every copy after the first is excluded", total, after_dup),
        ("   of which the first copy is in the other sheet (the sheets overlap in time)", m["cross_sheet_dup"],
         "information only, already counted in the line above", total, total),
        ("non-product stock codes (no digit). Top codes: " + m["top_non_product"], m["nonprod"],
         "excluded_non_product: shipping, fees, manual and adjustment lines are not products", after_dup, after_nonprod),
        ("price missing or not above 0 on a non-cancellation line", m["badprice"],
         "excluded_invalid_price", after_nonprod, after_price),
        ("cancellations (invoice number starts with C)", m["returns"],
         "kept as class return: they reduce net revenue", after_price, after_price),
        ("lines without a customer id (sales and returns only)", m["nocust"],
         "kept for revenue and product analysis; left out of customer analysis (RFM, cohorts)", after_price, after_price),
        ("negative quantity on a normal (non-C) sale line", m["negqty"],
         "measured only: kept in class sale", after_price, after_price),
        ("quantity not readable as a whole number", parse_issues["quantity"], "stored as empty in raw", total, total),
        ("price not readable as a number", parse_issues["unit_price"], "stored as empty in raw", total, total),
        ("date not readable", parse_issues["invoice_ts"], "stored as empty in raw", total, total),
    ]
    conn.execute(text("DELETE FROM ops.cleaning_log WHERE dataset = 'retail'"))
    conn.execute(
        text("INSERT INTO ops.cleaning_log (run_id, dataset, issue, rows_affected, action, rows_before, rows_after) "
             "VALUES (:run, 'retail', :issue, :n, :action, :before, :after)"),
        [{"run": run_id, "issue": i, "n": n, "action": a, "before": b, "after": af} for i, n, a, b, af in entries],
    )


def ingest_retail(run_id: int, directory: str | Path | None = None) -> RetailResult:
    path = find_retail_file(directory or RETAIL_DIR)
    if path is None:
        return RetailResult("skipped", "no retail file in data/raw/retail/, retail steps skipped")
    sha = file_sha256(path)
    engine = db.get_engine()
    with engine.connect() as conn:
        last = conn.execute(
            text("SELECT sha256 FROM ops.file_load_log WHERE file_name = :f ORDER BY loaded_at DESC LIMIT 1"),
            {"f": path.name}).scalar()
    if last == sha:
        return RetailResult("skipped", f"{path.name}: skipped (unchanged file)")

    cfg = load_column_config()
    parse_issues = {"quantity": 0, "unit_price": 0, "invoice_ts": 0}
    with engine.begin() as conn:  # one transaction for everything below
        conn.execute(text("TRUNCATE raw.retail_transactions RESTART IDENTITY"))
        for sheet, df in iter_retail_sheets(path, cfg):
            rows, issues = clean_sheet(df, sheet, cfg)
            _copy_rows(conn, rows, path.name)
            for k, v in issues.items():
                parse_issues[k] += v
            log.info("sheet '%s': %d lines copied into raw", sheet, len(rows))
        raw_total = conn.execute(text("SELECT count(*) FROM raw.retail_transactions")).scalar_one()
        build_staging(conn)
        m = _measure(conn)
        classes_sum = m["dup"] + m["nonprod"] + m["badprice"] + m["returns"] + m["sales"]
        if not (raw_total == m["total"] == classes_sum):  # reconciliation R-06
            raise AssertionError(f"R-06 failed: {raw_total} raw lines, {classes_sum} classified lines")
        _write_cleaning_log(conn, run_id, m, parse_issues)
        conn.execute(
            text("INSERT INTO ops.file_load_log (file_name, sha256, run_id, rows_in_file, rows_inserted, "
                 "rows_updated, rows_unchanged, rows_rejected) VALUES (:f, :sha, :run, :n, :n, 0, 0, 0) "
                 "ON CONFLICT (file_name, sha256) DO UPDATE SET run_id = EXCLUDED.run_id, "
                 "rows_in_file = EXCLUDED.rows_in_file, rows_inserted = EXCLUDED.rows_inserted, loaded_at = now()"),
            {"f": path.name, "sha": sha, "run": run_id, "n": raw_total})
    msg = (f"{path.name}: {raw_total} lines loaded. sale {m['sales']}, return {m['returns']}, excluded: "
           f"{m['dup']} duplicate, {m['nonprod']} non-product, {m['badprice']} invalid price")
    return RetailResult("loaded", msg, {"rows_in": raw_total, "rows_inserted": raw_total,
                                        "rows_updated": 0, "rows_unchanged": 0, "rows_rejected": 0})


# ---------- profile (answers the [VERIFY] questions from the loaded data) ----------

def profile_markdown() -> str:
    with db.get_engine().connect() as conn:
        sheets = conn.execute(text(
            "SELECT source_sheet, count(*) AS n, min(invoice_ts) AS first_ts, max(invoice_ts) AS last_ts, "
            "count(DISTINCT invoice_no) AS invoices FROM raw.retail_transactions GROUP BY 1 ORDER BY 1")).all()
        t = conn.execute(text(
            "SELECT count(*) AS n, min(invoice_ts) AS first_ts, max(invoice_ts) AS last_ts, "
            "count(DISTINCT customer_id) AS customers, count(DISTINCT stock_code) AS products, "
            "count(DISTINCT country) AS countries, count(*) FILTER (WHERE customer_id IS NULL) AS no_customer, "
            "count(*) FILTER (WHERE description IS NULL) AS no_description "
            "FROM raw.retail_transactions")).one()
        classes = conn.execute(text(
            "SELECT line_class, count(*) FROM staging.stg_retail_lines GROUP BY 1 ORDER BY 2 DESC")).all()
    lines = [
        "# Retail data profile (measured on the loaded file)", "",
        "Dataset: UCI Online Retail II. Licence: CC BY 4.0 (credit the author when you publish).",
        "Citation: Chen, D. (2012). Online Retail II [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C5CG6D",
        "", "## Sheets", "", "| Sheet | Lines | First date | Last date | Invoices |", "|---|---|---|---|---|",
    ]
    lines += [f"| {s.source_sheet} | {s.n:,} | {s.first_ts} | {s.last_ts} | {s.invoices:,} |" for s in sheets]
    lines += [
        "", "## Whole file", "",
        f"- Lines: {t.n:,} (the UCI page lists 1,067,371)",
        f"- Date range: {t.first_ts} to {t.last_ts}",
        f"- Distinct customers: {t.customers:,}; products: {t.products:,}; countries: {t.countries:,}",
        f"- Lines without a customer id: {t.no_customer:,}; without a description: {t.no_description:,}",
        "", "## Lines by class", "", "| Class | Lines |", "|---|---|",
    ]
    lines += [f"| {c} | {n:,} |" for c, n in classes]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    if sys.argv[1:] == ["profile"]:
        md = profile_markdown()
        PROFILE_PATH.parent.mkdir(parents=True, exist_ok=True)
        PROFILE_PATH.write_text(md, encoding="utf-8")
        print(md)
    else:
        print("usage: python -m auxen_growth.ingest.retail profile")