"""Run the MySQL ports of five portfolio queries and compare them with the PostgreSQL originals.

The needed tables are copied from PostgreSQL into a MySQL database (tables keep their names, without the mart. prefix).
Then each ported query runs on MySQL and the original runs on PostgreSQL; the rows must match.
Needs the Docker 'ports' profile (docker compose --profile ports up -d) and MYSQL_* settings in .env.
Run:  python scripts/run_mysql_ports.py
"""
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from .. import db
from ..config import ROOT, get_settings
from .portfolio import PORTED, PORTFOLIO_DIR, load_all, parse_blocks, run_query

MYSQL_PORTS_PATH = PORTFOLIO_DIR / "mysql" / "ports_mysql.sql"
SQLSERVER_PORTS_PATH = PORTFOLIO_DIR / "sqlserver" / "ports_sqlserver.sql"
CHUNK = 5000

# table -> (MySQL column definitions, the PostgreSQL query that supplies the rows)
TABLES = {
    "dim_channel": ("channel_key INT, channel_code VARCHAR(40)",
                    "SELECT channel_key, channel_code FROM mart.dim_channel"),
    "dim_date": ("date_key INT, month_start DATE",
                 "SELECT date_key, month_start FROM mart.dim_date"),
    "fact_lead": ("lead_id VARCHAR(20), channel_key INT, qualified_flag TINYINT, proposal_sent_date DATE, "
                  "outcome VARCHAR(10), created_date DATE, revenue_inr DECIMAL(14,2)",
                  "SELECT lead_id, channel_key, qualified_flag, proposal_sent_date, outcome, created_date, revenue_inr "
                  "FROM mart.fact_lead"),
    "fact_sales_line": ("customer_key INT NULL, date_key INT NULL, line_amount DECIMAL(18,4), is_return TINYINT",
                        "SELECT customer_key, date_key, line_amount, is_return FROM mart.fact_sales_line"),
}


class PortsError(Exception):
    """The MySQL ports cannot run. The message says what to do."""


def connect_mysql(database: str | None = None):
    try:
        import pymysql   # imported here, so the rest of the project works without the MySQL driver
    except ImportError:
        raise PortsError("The MySQL driver is not installed. Run: python -m pip install pymysql cryptography") from None
    s = get_settings()
    try:
        conn = pymysql.connect(host=s.mysql_host, port=s.mysql_port, user="root", password=s.mysql_root_password,
                               connect_timeout=5, autocommit=True)
    except pymysql.err.OperationalError as exc:
        raise PortsError(
            f"Cannot reach MySQL at {s.mysql_host}:{s.mysql_port} ({exc.args[-1]}). "
            "Start it with: docker compose --profile ports up -d, and check MYSQL_PORT and MYSQL_ROOT_PASSWORD in .env."
        ) from None
    name = database or s.mysql_database
    with conn.cursor() as cur:
        cur.execute(f"CREATE DATABASE IF NOT EXISTS `{name}`")
        cur.execute(f"USE `{name}`")
    return conn


def copy_tables(conn, tables=TABLES) -> dict:
    """Copy the needed tables from PostgreSQL into MySQL in chunks, so a million rows never sit in memory at once."""
    counts = {}
    with db.get_engine().connect() as pg:
        for name, (ddl, select) in tables.items():
            with conn.cursor() as cur:
                cur.execute(f"DROP TABLE IF EXISTS `{name}`")
                cur.execute(f"CREATE TABLE `{name}` ({ddl})")
                result = pg.execution_options(stream_results=True, max_row_buffer=CHUNK).exec_driver_sql(select)
                insert = f"INSERT INTO `{name}` VALUES ({', '.join(['%s'] * len(result.keys()))})"
                total = 0
                for chunk in result.partitions(CHUNK):
                    cur.executemany(insert, [tuple(r) for r in chunk])
                    total += len(chunk)
            counts[name] = total
    return counts


def _norm(value):
    if value is None:
        return None
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (Decimal, float, int)):
        return round(float(value), 4)
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def _norm_rows(rows) -> list:
    return sorted((tuple(_norm(v) for v in row) for row in rows), key=lambda r: tuple(str(x) for x in r))


def run_mysql_query(conn, sql: str):
    with conn.cursor() as cur:
        cur.execute(sql)
        return [d[0] for d in cur.description], list(cur.fetchall())


def compare_ports(conn) -> list[dict]:
    originals = {b["id"]: b for b in load_all()}
    ported = {b["id"]: b for b in parse_blocks(MYSQL_PORTS_PATH)}
    results = []
    for qid in PORTED:
        entry = {"id": qid, "postgres_rows": 0, "mysql_rows": 0, "match": False, "note": ""}
        try:
            pg_cols, pg_rows = run_query(originals[qid])
            my_cols, my_rows = run_mysql_query(conn, ported[qid]["sql"])
            entry.update(postgres_rows=len(pg_rows), mysql_rows=len(my_rows))
            if [c.lower() for c in pg_cols] != [c.lower() for c in my_cols]:
                entry["note"] = f"columns differ: {pg_cols} vs {my_cols}"
            elif _norm_rows(pg_rows) != _norm_rows(my_rows):
                entry["note"] = "rows differ"
            else:
                entry["match"] = True
        except Exception as exc:
            entry["note"] = f"{type(exc).__name__}: {str(exc)[:150]}"
        results.append(entry)
    return results


def main(argv=None) -> int:
    try:
        conn = connect_mysql()
    except PortsError as exc:
        print(f"Cannot run: {exc}")
        return 1
    counts = copy_tables(conn)
    print("copied into MySQL: " + ", ".join(f"{t} {n}" for t, n in counts.items()))
    results = compare_ports(conn)
    for r in results:
        print(f"{r['id']}  PostgreSQL {r['postgres_rows']:>6} rows  MySQL {r['mysql_rows']:>6} rows  "
              + ("MATCH" if r["match"] else f"DIFFERENT ({r['note']})"))
    ok = all(r["match"] for r in results)
    print("\nAll 5 MySQL ports return the same rows as PostgreSQL." if ok else "\nSome ports differ. See above.")
    print("SQL Server ports: syntax-ported, not executed.")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
