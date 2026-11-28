from sqlalchemy import text
from auxen_growth import pipeline

from auxen_growth.db import get_engine
from auxen_growth.gates import gate_check
from auxen_growth.pipeline import main

OPS_TABLES = {
    "pipeline_run", "file_load_log", "rejected_records", "record_change_log",
    "load_watermark", "dq_result", "cleaning_log", "kpi_threshold", "kpi_alert_log", "gate_values",
}


def test_gate_fails_below_minimum():
    result = gate_check("comparison_min_n", 3)
    assert not result.passed
    assert "insufficient data" in result.message


def test_gate_passes_at_minimum():
    assert gate_check("comparison_min_n", 10).passed


def test_init_db_creates_schemas_and_ops_tables():
    assert main(["init-db"]) == 0
    with get_engine().connect() as conn:
        tables = {r[0] for r in conn.execute(text(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'ops'"))}
        schemas = {r[0] for r in conn.execute(text("SELECT schema_name FROM information_schema.schemata"))}
    assert OPS_TABLES <= tables
    assert {"raw", "staging", "mart", "ops"} <= schemas


def test_gate_values_match_yaml():
    main(["init-db"])
    with get_engine().connect() as conn:
        n = conn.execute(text("SELECT comparison_min_n FROM ops.gate_values")).scalar_one()
    assert n == 10


def test_unbuilt_step_is_logged_as_skipped(monkeypatch):
    # A made-up step, so this test never breaks when a real step gets built.
    monkeypatch.setitem(pipeline.STEPS, "future-step", pipeline.not_built(99))
    pipeline.run_step("future-step")
    with get_engine().connect() as conn:
        row = conn.execute(text(
            "SELECT status, message FROM ops.pipeline_run WHERE step = 'future-step' ORDER BY run_id DESC LIMIT 1")).one()
    assert row.status == "skipped" and "Stage 99" in row.message