"""Data-quality checks (DQ-01 to DQ-19) and reconciliations, run by the dq step.

Results go into ops.dq_result (every run keeps its own rows). A failed check of severity error raises
DataQualityError AFTER the results are saved, so the step fails but you can still read what went wrong.
Warnings and notes are saved too; warnings must be explained in docs/assumptions.md.
Run `python -m auxen_growth.quality.checks` to print the latest results.
"""
import re
from dataclasses import dataclass
from datetime import date

import yaml
from sqlalchemy import text

from .. import db
from ..ingest import retail
from ..ingest.contracts import CONTRACTS
from .reconcile_db import DQ_DIR, run_reconciliation
from .results import CheckResult, run_sql_checks, store, table_exists

SAFE_NAME = re.compile(r"^[A-Za-z0-9_ ]+$")


class DataQualityError(Exception):
    """One or more error-level checks failed, or the checks could not run."""


@dataclass
class DqSummary:
    results: list[CheckResult]

    def failed(self, severity: str) -> list[CheckResult]:
        return [r for r in self.results if r.severity == severity and not r.passed]

    @property
    def errors(self) -> list[CheckResult]:
        return self.failed("error")

    @property
    def message(self) -> str:
        passed = sum(1 for r in self.results if r.passed)
        return (f"{len(self.results)} checks: {passed} passed, {len(self.errors)} errors, "
                f"{len(self.failed('warn'))} warnings, {len(self.failed('info'))} notes")


def _enum_ids_sql() -> str:
    """DQ-02: build the 'value not on the menu' query from the data contracts, so the menus live in one place."""
    parts = []
    for contract in CONTRACTS:
        label = contract.file_name.removesuffix(".csv")
        for col in contract.columns:
            if not col.allowed:
                continue
            for token in (contract.table.replace(".", "_"), col.name, contract.key, *col.allowed):
                if not SAFE_NAME.match(token):
                    raise ValueError(f"unsafe name in a data contract: {token!r}")
            values = ", ".join("'" + v + "'" for v in col.allowed)
            parts.append(
                f"SELECT '{label} ' || {contract.key} || ' {col.name}: ' || \"{col.name}\"::text FROM {contract.table} "
                f"WHERE \"{col.name}\" IS NOT NULL AND \"{col.name}\" NOT IN ({values})"
            )
    return "ARRAY(" + " UNION ALL ".join(parts) + ")"


def _expected_retail_dates() -> tuple[str, str]:
    cfg = yaml.safe_load(retail.COLUMNS_PATH.read_text(encoding="utf-8"))   # read now, so a changed path is honoured
    rng = cfg.get("expected_date_range") or {}
    try:
        start, end = date.fromisoformat(str(rng["start"])), date.fromisoformat(str(rng["end"]))
    except (KeyError, ValueError):
        raise DataQualityError("config/retail_columns.yaml needs expected_date_range with start and end as YYYY-MM-DD.") from None
    return start.isoformat(), end.isoformat()


def run_all(run_id: int) -> DqSummary:
    if not table_exists("mart.fact_lead"):
        raise DataQualityError("The mart tables are missing. Run build-marts before dq.")
    results = run_sql_checks(DQ_DIR / "dq_checks.sql", {"{{DQ02_IDS}}": _enum_ids_sql()})
    has_retail = table_exists("mart.fact_sales_line") and table_exists("staging.stg_retail_lines")
    if has_retail:
        start, end = _expected_retail_dates()
        results += run_sql_checks(DQ_DIR / "dq_checks_retail.sql", {"{{DATE_START}}": start, "{{DATE_END}}": end})
    results += run_reconciliation(has_retail)
    store(run_id, results)   # saved first, so the evidence survives an error
    summary = DqSummary(results)
    if summary.errors:
        n = len(summary.errors)
        raise DataQualityError(f"{n} error{'s' if n != 1 else ''}: " + "; ".join(
            f"{r.check_id} {r.stored_detail()}" for r in summary.errors))
    return summary


def latest_report() -> str:
    with db.get_engine().connect() as conn:
        rows = conn.execute(text(
            "SELECT check_id, severity, passed, failing_rows, detail FROM ops.dq_result "
            "WHERE run_id = (SELECT MAX(run_id) FROM ops.dq_result) ORDER BY check_id")).all()
    if not rows:
        return "No data-quality results yet. Run: python -m auxen_growth.pipeline dq"
    lines = [f"{'check':7} {'severity':8} {'result':6} {'rows':>5}  detail"]
    lines += [f"{c:7} {s:8} {'ok' if p else 'FAIL':6} {n:>5}  {d}" for c, s, p, n, d in rows]
    return "\n".join(lines)


if __name__ == "__main__":
    print(latest_report())
