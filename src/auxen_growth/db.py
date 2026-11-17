from functools import lru_cache
from pathlib import Path

import psycopg
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, Engine

from .config import get_settings

COUNT_KEYS = ("rows_in", "rows_inserted", "rows_updated", "rows_unchanged", "rows_rejected")


@lru_cache
def get_engine() -> Engine:
    s = get_settings()
    url = URL.create(
        "postgresql+psycopg",
        username=s.postgres_user,
        password=s.postgres_password,
        host=s.postgres_host,
        port=s.postgres_port,
        database=s.postgres_db,
    )
    return create_engine(url, pool_pre_ping=True)


def run_sql_file(path: str | Path) -> None:
    """Run every statement in a .sql file as one transaction (all or nothing)."""
    s = get_settings()
    sql = Path(path).read_text(encoding="utf-8")
    with psycopg.connect(
        host=s.postgres_host, port=s.postgres_port, dbname=s.postgres_db,
        user=s.postgres_user, password=s.postgres_password,
    ) as conn:
        conn.execute(sql)  # leaving the 'with' block commits; an error rolls back


def start_run(step: str) -> int:
    with get_engine().begin() as conn:
        return conn.execute(
            text("INSERT INTO ops.pipeline_run (step, status) VALUES (:step, 'running') RETURNING run_id"),
            {"step": step},
        ).scalar_one()


def finish_run(run_id: int, status: str, counts: dict | None = None, message: str | None = None) -> None:
    params = {k: (counts or {}).get(k) for k in COUNT_KEYS}
    params.update(run_id=run_id, status=status, message=message)
    with get_engine().begin() as conn:
        conn.execute(
            text(
                "UPDATE ops.pipeline_run SET finished_at = now(), status = :status, "
                "rows_in = :rows_in, rows_inserted = :rows_inserted, rows_updated = :rows_updated, "
                "rows_unchanged = :rows_unchanged, rows_rejected = :rows_rejected, message = :message "
                "WHERE run_id = :run_id"
            ),
            params,
        )


def mark_stale_runs() -> int:
    """Any run still 'running' belongs to a crashed earlier attempt: mark it failed."""
    with get_engine().begin() as conn:
        result = conn.execute(
            text(
                "UPDATE ops.pipeline_run SET status = 'failed', finished_at = now(), "
                "message = 'marked failed: still running when a new init-db started' "
                "WHERE status = 'running'"
            )
        )
        return result.rowcount