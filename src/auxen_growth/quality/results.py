"""Shared pieces for the quality checks: a result record, running a check query, and saving results."""
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import text

from .. import db


@dataclass
class CheckResult:
    check_id: str
    severity: str          # error | warn | info
    description: str
    failing_rows: int      # 0 means the check passed
    detail: str | None = None

    @property
    def passed(self) -> bool:
        return self.failing_rows == 0

    def stored_detail(self) -> str:
        return self.description + (f" | {self.detail}" if self.detail else "")


def run_sql_checks(path: str | Path, replacements: dict | None = None) -> list[CheckResult]:
    """Run one check file (a single query with one row per check). Markers like {{DATE_START}} are filled in first."""
    sql = Path(path).read_text(encoding="utf-8")
    for marker, value in (replacements or {}).items():
        sql = sql.replace(marker, value)
    with db.get_engine().connect() as conn:
        rows = conn.exec_driver_sql(sql).all()
    return [CheckResult(r[0], r[1], r[2], int(r[3] or 0), r[4]) for r in rows]


def store(run_id: int, results: list[CheckResult]) -> None:
    with db.get_engine().begin() as conn:
        conn.execute(
            text("INSERT INTO ops.dq_result (run_id, check_id, severity, passed, failing_rows, detail) "
                 "VALUES (:run, :cid, :sev, :ok, :n, :detail)"),
            [{"run": run_id, "cid": r.check_id, "sev": r.severity, "ok": r.passed,
              "n": r.failing_rows, "detail": r.stored_detail()} for r in results],
        )


def table_exists(name: str) -> bool:
    with db.get_engine().connect() as conn:
        return bool(conn.execute(text("SELECT to_regclass(:n) IS NOT NULL"), {"n": name}).scalar())
