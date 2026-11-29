"""build-marts: rebuild the warehouse tables (dimensions and facts) from raw and staging.

Every run rebuilds everything from scratch, so running it twice gives the same result.
Each SQL file runs as one transaction: it is saved completely or not at all.
"""
import csv
import logging
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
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
RFM_PATH = ROOT / "config" / "rfm_segments.yaml"
KPI_PATH = ROOT / "config" / "kpi_thresholds.csv"

# Order matters: dimensions first, then the staging views that use them, then the facts.
AFTER_SEED_FILES = ("03_staging.sql", "05_facts.sql", "06_views_funnel.sql", "07_views_finance.sql", "08_views_content.sql")
# Retail order: dimensions, facts, then indexes (so the views and the RFM table build faster), then views.
RETAIL_FILES = ("04a_dims_retail.sql", "05a_facts_retail.sql", "11a_indexes_retail.sql", "09_views_retail.sql")
LAST_FILES = ("10_kpi_alerts.sql", "11_indexes.sql")
AUXEN_VIEWS = ("v_funnel_by_channel", "v_funnel_by_service", "v_funnel_by_client_type", "v_funnel_by_region",
               "v_stage_conversion", "v_monthly_pipeline", "v_cycle_time", "v_channel_scorecard", "v_lost_reasons",
               "v_cohort_win_rate", "v_monthly_booked_revenue", "v_service_profitability", "v_client_concentration",
               "v_repeat_clients", "v_content_performance", "v_post_to_lead_link", "v_kpi_alerts", "v_pipeline_health")
RETAIL_VIEWS = ("v_retail_kpis", "v_retail_monthly_revenue", "v_retail_cohort_retention", "v_retail_rfm_scored",
                "v_retail_rfm_segments", "v_retail_pareto_customers", "v_retail_pareto_products",
                "v_retail_country_revenue", "v_retail_returns")
BOUNDS = ("r_min", "r_max", "f_min", "f_max", "m_min", "m_max")
AUXEN_TABLES = ("dim_date", "dim_channel", "dim_service", "dim_client",
                "fact_lead", "fact_lead_stage", "fact_project", "fact_post")
RETAIL_TABLES = ("dim_customer", "dim_product", "dim_country", "fact_sales_line", "fact_invoice", "retail_rfm",
                 "mv_retail_monthly_revenue")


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


def _seed_kpi_thresholds() -> None:
    """Copy config/kpi_thresholds.csv into ops.kpi_threshold (replaces what was there)."""
    rows = []
    with open(KPI_PATH, encoding="utf-8-sig", newline="") as f:
        for n, rec in enumerate(csv.DictReader(f), start=2):
            try:
                comparison = rec["comparison"].strip()
                if comparison not in ("lte", "lt", "gte", "gt"):
                    raise ValueError(f"comparison must be lte, lt, gte or gt, not '{comparison}'")
                active = rec["active"].strip().lower()
                if active not in ("true", "false"):
                    raise ValueError("active must be true or false")
                rows.append({
                    "m": rec["metric"].strip(), "c": comparison, "t": Decimal(rec["threshold"].strip()),
                    "w": int(rec["window_days"]), "n": int(rec["min_n"]), "a": active == "true",
                })
            except (KeyError, ValueError, InvalidOperation) as exc:
                raise MartBuildError(f"config/kpi_thresholds.csv line {n}: {exc}") from None
    with db.get_engine().begin() as conn:
        conn.execute(text("DELETE FROM ops.kpi_threshold"))
        if rows:
            conn.execute(text("INSERT INTO ops.kpi_threshold (metric, comparison, threshold, window_days, min_n, active) "
                              "VALUES (:m, :c, :t, :w, :n, :a)"), rows)


def _seed_rfm_rules() -> None:
    """Copy config/rfm_segments.yaml into mart.rfm_segment_rules, in priority order (first match wins)."""
    data = yaml.safe_load(RFM_PATH.read_text(encoding="utf-8")) or {}
    segments = data.get("segments") or []
    if not segments:
        raise MartBuildError("config/rfm_segments.yaml has no segments.")
    rows = []
    for i, seg in enumerate(segments, start=1):
        unknown = set(seg) - {"name", *BOUNDS}
        if "name" not in seg or unknown:
            raise MartBuildError(f"config/rfm_segments.yaml segment {i}: needs a name; unknown keys: {sorted(unknown) or 'none'}")
        rows.append({"p": i, "s": seg["name"], **{b: seg.get(b) for b in BOUNDS}})
    with db.get_engine().begin() as conn:
        conn.execute(text("DELETE FROM mart.rfm_segment_rules"))
        conn.execute(text("INSERT INTO mart.rfm_segment_rules (priority, segment, r_min, r_max, f_min, f_max, m_min, m_max) "
                          "VALUES (:p, :s, :r_min, :r_max, :f_min, :f_max, :m_min, :m_max)"), rows)


def _check_views_exist(names: tuple) -> None:
    with db.get_engine().connect() as conn:
        found = {r[0] for r in conn.execute(text("SELECT viewname FROM pg_views WHERE schemaname = 'mart'"))}
    missing = [v for v in names if v not in found]
    if missing:
        raise MartBuildError(f"views missing after the build: {missing}")


def build_marts(run_id: int) -> MartResult:
    channels = _load_mapping(CHANNELS_PATH, SOURCES, "config/channels.yaml")
    services = _load_mapping(SERVICES_PATH, SERVICES, "config/services.yaml")

    db.run_sql_file(SQL_DIR / "04_dims.sql")
    _seed(channels, services)
    _seed_kpi_thresholds()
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
        _seed_rfm_rules()
        tables += RETAIL_TABLES
    else:
        log.warning("no staging.stg_retail_lines yet, retail marts skipped (run ingest-retail first)")
        with db.get_engine().begin() as conn:  # never leave old retail marts behind
            conn.execute(text("DROP TABLE IF EXISTS mart.fact_invoice, mart.fact_sales_line, mart.dim_product, "
                              "mart.dim_customer, mart.dim_country, mart.retail_rfm, mart.rfm_segment_rules CASCADE"))

    for name in LAST_FILES:
        log.info("running %s", name)
        db.run_sql_file(SQL_DIR / name)
    _check_views_exist(AUXEN_VIEWS + (RETAIL_VIEWS if has_retail else ()))

    counts = {}
    with db.get_engine().connect() as conn:
        for t in tables:
            counts[t] = conn.execute(text(f"SELECT count(*) FROM mart.{t}")).scalar_one()
    n_views = len(AUXEN_VIEWS) + (len(RETAIL_VIEWS) if has_retail else 0)
    message = "rebuilt: " + ", ".join(f"{t} {n}" for t, n in counts.items()) + f"; {n_views} views ready"
    if not has_retail:
        message += " (retail marts skipped: no retail data loaded)"
    return MartResult("success", message, counts)
