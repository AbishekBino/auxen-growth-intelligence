"""Read, check and load the four Auxen CSV files (blueprint Sections 10 and 11).

Bad rows are rejected (and logged with a rule id); a bad file header aborts only that file.
Every file is loaded in ONE transaction, so a crash never leaves half a file behind.
"""
import hashlib
import json
import logging
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path

import pandas as pd
from sqlalchemy import text

from .. import db
from ..config import ROOT
from .contracts import COSTS, LEADS, POSTS, PROJECTS, Column, FileContract

log = logging.getLogger("auxen_growth")

AUXEN_DIR = ROOT / "data" / "raw" / "auxen"

# Load order matters: projects point at leads, costs point at projects.
# The second item is the SQL that lists the parent ids used by rules V-09 and V-10.
LOAD_ORDER = (
    (LEADS, None),
    (PROJECTS, "SELECT lead_id FROM raw.auxen_leads"),
    (COSTS, "SELECT project_id FROM raw.auxen_projects"),
    (POSTS, None),
)

# Empty cell -> this value (only for these columns)
DEFAULTS = {
    "auxen_leads.csv": {"qualified_flag": False, "ad_spend_inr": Decimal("0")},
}


class FileLevelError(Exception):
    """The whole file is unusable. The message is written for the owner to read."""


class IngestError(Exception):
    """One or more files were aborted. Raised after all files were tried."""


@dataclass
class LoadResult:
    file_name: str
    status: str  # loaded | skipped | missing
    rows_in: int = 0
    inserted: int = 0
    updated: int = 0
    unchanged: int = 0
    rejected: int = 0
    note: str = ""

    def describe(self) -> str:
        if self.status == "loaded":
            return (f"{self.file_name}: {self.rows_in} rows in, {self.inserted} inserted, "
                    f"{self.updated} updated, {self.unchanged} unchanged, {self.rejected} rejected")
        return f"{self.file_name}: {self.status} ({self.note})"


@dataclass
class IngestSummary:
    results: list[LoadResult] = field(default_factory=list)
    aborted: list[str] = field(default_factory=list)

    @property
    def status(self) -> str:
        return "skipped" if all(r.status == "missing" for r in self.results) else "success"

    @property
    def counts(self) -> dict:
        loaded = [r for r in self.results if r.status == "loaded"]
        return {
            "rows_in": sum(r.rows_in for r in loaded),
            "rows_inserted": sum(r.inserted for r in loaded),
            "rows_updated": sum(r.updated for r in loaded),
            "rows_unchanged": sum(r.unchanged for r in loaded),
            "rows_rejected": sum(r.rejected for r in loaded),
        }

    @property
    def message(self) -> str:
        return "; ".join(r.describe() for r in self.results)


# ---------- reading ----------

def file_sha256(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_contract_csv(path: str | Path, contract: FileContract) -> pd.DataFrame:
    """Read a CSV as plain text. Returns the contract columns plus _row (the line number in the file)."""
    path = Path(path)
    try:
        df = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig", skip_blank_lines=False)
    except pd.errors.EmptyDataError:
        raise FileLevelError(f"{path.name}: the file is empty. Start from data/templates/{path.name}.") from None
    except UnicodeDecodeError:
        raise FileLevelError(
            f"{path.name}: not saved as UTF-8. In Excel use Save As, then 'CSV UTF-8 (Comma delimited)'."
        ) from None
    except pd.errors.ParserError as exc:
        raise FileLevelError(
            f"{path.name}: could not be read as a table ({exc}). "
            "If a text cell contains a comma, put quotes around that cell."
        ) from None

    df.columns = [str(c).strip() for c in df.columns]
    if len(df.columns) == 1 and ";" in df.columns[0]:
        raise FileLevelError(f"{path.name}: looks semicolon-separated. Save as 'CSV UTF-8 (Comma delimited)'.")
    missing = [c for c in contract.column_names if c not in df.columns]
    if missing:
        raise FileLevelError(
            f"{path.name}: missing column(s): {', '.join(missing)}. Compare with data/templates/{path.name}."
        )
    extra = [c for c in df.columns if c not in contract.column_names]
    if extra:
        log.warning("%s: ignoring unknown column(s): %s", path.name, ", ".join(extra))

    df = df[contract.column_names].apply(lambda s: s.str.strip())
    df.insert(0, "_row", range(2, len(df) + 2))  # line 1 is the header
    return df[(df[contract.column_names] != "").any(axis=1)].reset_index(drop=True)  # drop blank lines


# ---------- parsing and validating ----------

def _parse(col: Column, raw: str):
    """Return (value, None) or (None, (rule_id, reason)). An empty cell gives (None, None)."""
    if raw == "":
        return None, None
    name, kind = col.name, col.type
    if col.allowed:
        canonical = {a.lower(): a for a in col.allowed}.get(raw.lower())
        if canonical is None:
            return None, ("V-02", f"{name}: '{raw}' is not allowed. Use one of: {', '.join(col.allowed)}")
        return canonical, None
    if kind == "text":
        return raw, None
    if kind == "boolean":
        if raw.lower() in ("true", "false"):
            return raw.lower() == "true", None
        return None, ("V-08", f"{name}: '{raw}' must be true or false")
    if kind == "date":
        try:
            return datetime.strptime(raw, "%Y-%m-%d").date(), None
        except ValueError:
            return None, ("V-08", f"{name}: '{raw}' is not a date. Use YYYY-MM-DD, for example 2026-11-17")
    if kind == "datetime":
        for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S"):
            try:
                return datetime.strptime(raw, fmt), None
            except ValueError:
                pass
        return None, ("V-08", f"{name}: '{raw}' is not a date and time. Use YYYY-MM-DD HH:MM, for example 2026-11-17 18:30")
    # number or integer
    try:
        d = Decimal(raw)
    except InvalidOperation:
        hint = " (write 50000, not 50,000 or a currency sign)" if ("," in raw or "₹" in raw) else ""
        return None, ("V-08", f"{name}: '{raw}' is not a number{hint}")
    if not d.is_finite():
        return None, ("V-08", f"{name}: '{raw}' is not a usable number")
    limit = 2_147_483_647 if kind == "integer" else (10**6 if name.endswith("_hours") else 10**10)
    if abs(d) >= limit:
        return None, ("V-08", f"{name}: {raw} is too large")
    if kind == "integer":
        if d != d.to_integral_value():
            return None, ("V-08", f"{name}: '{raw}' must be a whole number")
        return int(d), None
    return d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), None


def _cross_checks(contract: FileContract, v: dict, parent_ids: set | None) -> list[tuple[str, str]]:
    out = []
    for col in contract.columns:  # V-07
        val = v[col.name]
        if col.type in ("number", "integer") and val is not None and val < 0:
            out.append(("V-07", f"{col.name} is negative ({val})"))

    if contract.file_name == LEADS.file_name:
        created, outcome_date = v["created_date"], v["outcome_date"]
        if v["outcome"] in ("won", "lost") and outcome_date is None:
            out.append(("V-03", f"outcome is {v['outcome']} but outcome_date is empty"))
        if created and outcome_date and outcome_date < created:
            out.append(("V-04", "outcome_date is before created_date"))
        if created and v["qualified_date"] and v["qualified_date"] < created:
            out.append(("V-04", "qualified_date is before created_date"))
        if v["qualified_flag"] is True and v["qualified_date"] is None:
            out.append(("V-05", "qualified_flag is true but qualified_date is empty"))
        if v["outcome"] == "won" and v["client_id"] is None:
            out.append(("V-06", "outcome is won but client_id is empty"))
    elif contract.file_name == PROJECTS.file_name:
        if v["lead_id"] is not None and parent_ids is not None and v["lead_id"] not in parent_ids:
            out.append(("V-09", f"lead_id '{v['lead_id']}' is not in auxen_leads"))
        if v["start_date"] and v["delivery_date"] and v["delivery_date"] < v["start_date"]:
            out.append(("V-12", "delivery_date is before start_date"))
    elif contract.file_name == COSTS.file_name:
        if v["project_id"] is not None and parent_ids is not None and v["project_id"] not in parent_ids:
            out.append(("V-10", f"project_id '{v['project_id']}' is not in auxen_projects"))
    elif contract.file_name == POSTS.file_name:
        reach = v["reach"]
        if reach is not None and (v["saves"] or 0) + (v["shares"] or 0) > reach:
            out.append(("V-11", "saves + shares is more than reach"))
    return out


def validate_rows(
    df: pd.DataFrame, contract: FileContract, parent_ids: set | None = None
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Split rows into (valid_df, rejected_df). A row breaking two rules appears twice in rejected_df."""
    defaults = DEFAULTS.get(contract.file_name, {})
    counts = df.loc[df[contract.key] != "", contract.key].value_counts()
    duplicated = set(counts[counts > 1].index)

    valid_rows, rejects = [], []
    for rec in df.to_dict("records"):
        key = rec[contract.key]
        violations = []
        if key == "":
            violations.append(("V-01", f"{contract.key} is missing"))
        elif key in duplicated:
            violations.append(("V-01", f"{contract.key} '{key}' appears more than once in this file"))

        values = {}
        for col in contract.columns:
            raw = rec[col.name]
            if col.name == contract.key:
                values[col.name] = key or None
                continue
            if raw == "" and col.required:
                violations.append(("V-02" if col.allowed else "V-08", f"{col.name} is required but empty"))
            value, error = _parse(col, raw)
            if error:
                violations.append(error)
            if raw == "" and col.name in defaults:
                value = defaults[col.name]
            values[col.name] = value

        violations += _cross_checks(contract, values, parent_ids)
        if violations:
            payload = {c: rec[c] for c in contract.column_names} | {"_row": rec["_row"]}
            for rule_id, reason in violations:
                rejects.append({
                    "_row": rec["_row"], "record_id": key or f"row {rec['_row']}",
                    "rule_id": rule_id, "reason": reason, "raw_payload": payload,
                })
        else:
            valid_rows.append(values)

    valid = pd.DataFrame(valid_rows, columns=contract.column_names, dtype=object)
    rejected = pd.DataFrame(rejects, columns=["_row", "record_id", "rule_id", "reason", "raw_payload"])
    return valid, rejected


def row_hash(df: pd.DataFrame, columns: list[str]) -> pd.Series:
    """A fingerprint of each row. Same values give the same fingerprint; any change gives a new one."""
    def one(rec: dict) -> str:
        joined = "\x1f".join(db.norm_value(rec[c]) for c in columns)
        return hashlib.sha256(joined.encode("utf-8")).hexdigest()

    return pd.Series([one(r) for r in df[columns].to_dict("records")], index=df.index, dtype=object)


# ---------- loading ----------

def _write_rejects(conn, run_id: int, file_name: str, rejected: pd.DataFrame) -> None:
    if rejected.empty:
        return
    rows = [
        {
            "run_id": run_id, "source_file": file_name, "record_id": r["record_id"],
            "rule_id": r["rule_id"], "reason": r["reason"],
            "payload": json.dumps(r["raw_payload"], ensure_ascii=False),
        }
        for r in rejected.to_dict("records")
    ]
    conn.execute(
        text(
            "INSERT INTO ops.rejected_records (run_id, source_file, record_id, rule_id, reason, raw_payload) "
            "VALUES (:run_id, :source_file, :record_id, :rule_id, :reason, CAST(:payload AS jsonb))"
        ),
        rows,
    )


def _load_one(contract: FileContract, path: Path, run_id: int, parent_sql: str | None) -> LoadResult:
    sha = file_sha256(path)
    engine = db.get_engine()
    with engine.connect() as conn:
        last = conn.execute(
            text("SELECT sha256 FROM ops.file_load_log WHERE file_name = :f ORDER BY loaded_at DESC LIMIT 1"),
            {"f": path.name},
        ).scalar()
    if last == sha:
        return LoadResult(path.name, "skipped", note="unchanged file")

    df = read_contract_csv(path, contract)  # may raise FileLevelError before anything is written

    schema, table = contract.table.split(".")
    with engine.begin() as conn:  # one transaction: everything below is saved together or not at all
        parent_ids = {r[0] for r in conn.execute(text(parent_sql))} if parent_sql else None
        valid, rejected = validate_rows(df, contract, parent_ids)
        valid["row_hash"] = row_hash(valid, contract.column_names)
        valid["source_file"] = path.name
        _write_rejects(conn, run_id, path.name, rejected)
        inserted, updated, unchanged = db.upsert_df(valid, schema, table, contract.key, run_id=run_id, conn=conn)

        rejected_rows = int(rejected["_row"].nunique()) if not rejected.empty else 0
        rows_in = len(df)
        if rows_in != inserted + updated + unchanged + rejected_rows:  # reconciliation R-01
            raise AssertionError(
                f"R-01 failed for {path.name}: {rows_in} rows in, but {inserted}+{updated}+{unchanged}+{rejected_rows} accounted for"
            )
        conn.execute(
            text(
                "INSERT INTO ops.file_load_log (file_name, sha256, run_id, rows_in_file, rows_inserted, "
                "rows_updated, rows_unchanged, rows_rejected) "
                "VALUES (:f, :sha, :run, :n, :i, :u, :s, :r) "
                "ON CONFLICT (file_name, sha256) DO UPDATE SET run_id = EXCLUDED.run_id, "
                "rows_in_file = EXCLUDED.rows_in_file, rows_inserted = EXCLUDED.rows_inserted, "
                "rows_updated = EXCLUDED.rows_updated, rows_unchanged = EXCLUDED.rows_unchanged, "
                "rows_rejected = EXCLUDED.rows_rejected, loaded_at = now()"
            ),
            {"f": path.name, "sha": sha, "run": run_id, "n": rows_in, "i": inserted,
             "u": updated, "s": unchanged, "r": rejected_rows},
        )
    if rejected_rows:
        log.warning("%s: %d row(s) rejected. See ops.rejected_records (rule_id, reason).", path.name, rejected_rows)
    return LoadResult(path.name, "loaded", rows_in, inserted, updated, unchanged, rejected_rows)


def load_leads(path, run_id): return _load_one(LEADS, Path(path), run_id, None)
def load_projects(path, run_id): return _load_one(PROJECTS, Path(path), run_id, LOAD_ORDER[1][1])
def load_project_costs(path, run_id): return _load_one(COSTS, Path(path), run_id, LOAD_ORDER[2][1])
def load_posts(path, run_id): return _load_one(POSTS, Path(path), run_id, None)


def ingest_all(run_id: int, directory: str | Path | None = None) -> IngestSummary:
    """Try every file. A broken file is skipped and reported; the other files still load."""
    summary = IngestSummary()
    for contract, parent_sql in LOAD_ORDER:
        path = Path(directory or AUXEN_DIR) / contract.file_name
        if not path.exists():
            summary.results.append(LoadResult(contract.file_name, "missing", note="file not found, skipped"))
            continue
        try:
            summary.results.append(_load_one(contract, path, run_id, parent_sql))
        except FileLevelError as exc:
            summary.aborted.append(str(exc))
    return summary
