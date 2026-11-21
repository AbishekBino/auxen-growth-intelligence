import re
from datetime import date, datetime
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

import pandas as pd
import psycopg
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, Connection, Engine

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

_IDENT = re.compile(r"^[a-z_][a-z0-9_]*$")


def _ident(name: str) -> str:
    """Only plain table and column names may be placed inside SQL text."""
    if not _IDENT.match(name):
        raise ValueError(f"unsafe SQL name: {name!r}")
    return name


def norm_value(v) -> str:
    """Turn one value into a stable text form, so the same value always gives the same fingerprint."""
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, Decimal):
        return format(v.normalize(), "f")
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    return str(v)


def upsert_df(
    df: pd.DataFrame, schema: str, table: str, pk: str,
    *, run_id: int | None = None, conn: Connection | None = None,
) -> tuple[int, int, int]:
    """Insert new keys, update rows whose row_hash changed, skip identical rows.

    df must hold every column to write, including pk, row_hash and source_file.
    Returns (inserted, updated, unchanged). Pass conn to run inside the caller's transaction.
    """
    if conn is None:
        with get_engine().begin() as own:
            return upsert_df(df, schema, table, pk, run_id=run_id, conn=own)
    if df.empty:
        return 0, 0, 0

    qualified = f"{_ident(schema)}.{_ident(table)}"
    pk = _ident(pk)
    cols = [_ident(c) for c in df.columns]
    records = df.to_dict("records")

    rows = conn.execute(
        text(f"SELECT * FROM {qualified} WHERE {pk} = ANY(:keys)"),
        {"keys": [r[pk] for r in records]},
    ).mappings()
    existing = {row[pk]: dict(row) for row in rows}

    to_insert, to_update, unchanged = [], [], 0
    for rec in records:
        old = existing.get(rec[pk])
        if old is None:
            to_insert.append(rec)
        elif old["row_hash"] == rec["row_hash"]:
            unchanged += 1
        else:
            to_update.append((rec, old))

    if to_insert:
        col_list = ", ".join(cols)
        placeholders = ", ".join(f":{c}" for c in cols)
        conn.execute(text(f"INSERT INTO {qualified} ({col_list}) VALUES ({placeholders})"), to_insert)

    if to_update:
        data_cols = [c for c in cols if c != pk]
        set_clause = ", ".join(f"{c} = :{c}" for c in data_cols)
        conn.execute(
            text(f"UPDATE {qualified} SET {set_clause}, updated_at = now() WHERE {pk} = :{pk}"),
            [rec for rec, _ in to_update],
        )
        skip = {pk, "row_hash", "source_file"}
        changes = [
            {
                "t": f"{schema}.{table}", "pk": str(rec[pk]),
                "old": old["row_hash"], "new": rec["row_hash"],
                "fields": [c for c in cols if c not in skip and norm_value(rec[c]) != norm_value(old[c])],
                "run": run_id,
            }
            for rec, old in to_update
        ]
        conn.execute(
            text(
                "INSERT INTO ops.record_change_log (table_name, pk, old_hash, new_hash, changed_fields, run_id) "
                "VALUES (:t, :pk, :old, :new, :fields, :run)"
            ),
            changes,
        )
    return len(to_insert), len(to_update), unchanged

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