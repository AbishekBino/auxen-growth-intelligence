"""build-marts: rebuild the warehouse tables (dimensions and facts) from raw and staging.

Every run rebuilds everything from scratch, so running it twice gives the same result.
Each SQL file runs as one transaction: it is saved completely or not at all.
"""
import logging
from dataclasses import dataclass
from pathlib import Path

import yaml
from sqlalchemy import text

from .. import db
from ..config import ROOT, get_settings
from ..ingest.contracts import SERVICES, SOURCES

log = logging.getLogger("auxen_growth")

SQL_DIR = ROOT / "sql"
CHANNELS_PATH = ROOT / "config" / "channels.yaml"
SERVICES_PATH = ROOT / "config" / "services.yaml"

# Order matters: dimensions first, then the staging views that use them, then the facts.
AFTER_SEED_FILES = ("03_staging.sql", "05_facts.sql")
RETAIL_FILES = ("04a_dims_retail.sql", "05a_facts_retail.sql")
AUXEN_TABLES = ("dim_date", "dim_channel", "dim_service", "dim_client",
                "fact_lead", "fact_lead_stage", "fact_project", "fact_post")
RETAIL_TABLES = ("dim_customer", "dim_product", "dim_country", "fact_sales_line", "fact_invoice")


class MartBuildError(Exception):
    """A setup problem the owner can fix. The message says how."""


@dataclass
class MartResult:
    status: str
    message: str
    counts: dict


def _load_mapping(path: Path, expected: tuple, label: str) -> dict:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    missing = sorted(set(expected) - set(data))
    unexpected = sorted(set(data) - set(expected))
    if missing or unexpected:
        raise MartBuildError(
            f"{label} must list exactly the known codes. Missing: {missing or 'none'}. Unexpected: {unexpected or 'none'}."
        )
    empty = [k for k, v in data.items() if not isinstance(v, str) or not v.strip()]
    if empty:
        raise MartBuildError(f"{label}: these codes have no group: {sorted(empty)}")
    return data


def _seed(channels: dict, services: dict) -> None:
    rate = get_settings().internal_hourly_rate_inr
    with db.get_engine().begin() as conn:
        conn.execute(text("INSERT INTO mart.model_params (hourly_rate_inr) VALUES (:r)"), {"r": rate})
        conn.execute(
            text("INSERT INTO mart.dim_channel (channel_key, channel_code, channel_group) VALUES (:k, :c, :g)"),
            [{"k": i, "c": code, "g": group} for i, (code, group) in enumerate(sorted(channels.items()), 1)],
        )
        conn.execute(
            text("INSERT INTO mart.dim_service (service_key, service_code, service_family) VALUES (:k, :c, :f)"),
            [{"k": i, "c": code, "f": fam} for i, (code, fam) in enumerate(sorted(services.items()), 1)],
        )


def build_marts(run_id: int) -> MartResult:
    channels = _load_mapping(CHANNELS_PATH, SOURCES, "config/channels.yaml")
    services = _load_mapping(SERVICES_PATH, SERVICES, "config/services.yaml")

    db.run_sql_file(SQL_DIR / "04_dims.sql")
    _seed(channels, services)
    for name in AFTER_SEED_FILES:
        log.info("running %s", name)
        db.run_sql_file(SQL_DIR / name)

    with db.get_engine().connect() as conn:
        has_retail = conn.execute(text("SELECT to_regclass('staging.stg_retail_lines') IS NOT NULL")).scalar_one()
    tables = list(AUXEN_TABLES)
    if has_retail:
        for name in RETAIL_FILES:
            log.info("running %s", name)
            db.run_sql_file(SQL_DIR / name)
        tables += RETAIL_TABLES
    else:
        log.warning("no staging.stg_retail_lines yet, retail marts skipped (run ingest-retail first)")
        with db.get_engine().begin() as conn:  # never leave old retail marts behind
            conn.execute(text("DROP TABLE IF EXISTS mart.fact_invoice, mart.fact_sales_line, mart.dim_product, "
                              "mart.dim_customer, mart.dim_country CASCADE"))

    counts = {}
    with db.get_engine().connect() as conn:
        for t in tables:
            counts[t] = conn.execute(text(f"SELECT count(*) FROM mart.{t}")).scalar_one()
    message = "rebuilt: " + ", ".join(f"{t} {n}" for t, n in counts.items())
    if not has_retail:
        message += " (retail marts skipped: no retail data loaded)"
    return MartResult("success", message, counts)