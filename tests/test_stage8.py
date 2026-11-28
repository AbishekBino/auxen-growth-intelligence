"""Stage 8 tests: data-quality checks, reconciliations R-01 to R-07 and R-09, and crash recovery (T-10).
All data here is SYNTHETIC. Problems are planted on purpose to prove each check notices them."""
import pytest
import yaml
from sqlalchemy import text

from auxen_growth import db
from auxen_growth.db import get_engine
from auxen_growth.ingest import auxen_files, retail
from auxen_growth.ingest.auxen_files import ingest_all
from auxen_growth.ingest.contracts import COSTS, LEADS, POSTS, PROJECTS
from auxen_growth.ingest.retail import ingest_retail
from auxen_growth.pipeline import main
from auxen_growth.quality import checks
from auxen_growth.quality.checks import DataQualityError
from test_stage4 import cost, lead, post, project, write_csv, write_good_set
from test_stage6 import build, retail_folder, write_auxen

pytestmark = pytest.mark.usefixtures("clean_db")


def rows(sql):
    with get_engine().connect() as conn:
        return [dict(r) for r in conn.execute(text(sql)).mappings()]


def scalar(sql):
    with get_engine().connect() as conn:
        return conn.execute(text(sql)).scalar()


def execute(sql):
    with get_engine().begin() as conn:
        conn.execute(text(sql))


def stored(run_id):
    return {r["check_id"]: r for r in rows(f"SELECT * FROM ops.dq_result WHERE run_id = {run_id}")}


def failed_ids(run_id):
    return {k for k, r in stored(run_id).items() if not r["passed"]}


def test_clean_data_passes_every_error_check_and_reports_the_known_findings(tmp_path):
    write_auxen(tmp_path)
    build()
    summary = checks.run_all(1)
    assert len(summary.results) == 25
    assert summary.message == "25 checks: 18 passed, 0 errors, 5 warnings, 2 notes"
    assert failed_ids(1) == {"DQ-09", "DQ-11", "DQ-15", "DQ-18", "R-05b", "DQ-14", "R-04b"}
    st = stored(1)
    assert st["DQ-14"]["failing_rows"] == 2 and "TP-0003" in st["DQ-14"]["detail"]       # projects with no cost row
    assert st["DQ-15"]["failing_rows"] == 1 and "TP-0002" in st["DQ-15"]["detail"]       # an all-empty cost row
    assert st["R-05b"]["failing_rows"] == 1 and "proposal 1, won 2" in st["R-05b"]["detail"]
    assert st["R-04b"]["failing_rows"] == 2 and "revenue 15000" in st["R-04b"]["detail"]
    assert st["R-02"]["passed"] and st["R-03"]["passed"] and st["R-04"]["passed"] and st["R-01"]["passed"]
    assert st["DQ-01"]["detail"].startswith("duplicate ids")


def test_planted_errors_are_caught_and_block_the_step(tmp_path):
    write_auxen(tmp_path)
    cols = "(lead_id, created_date, source, lead_type, service_interest, qualified_flag, outcome, row_hash, source_file"
    vals = "'inbound', 'web_dev'"
    execute(f"INSERT INTO raw.auxen_leads {cols}) VALUES ('TL-9003', '2026-03-01', 'referral', {vals}, false, 'lost', 'h', 't')")
    execute(f"INSERT INTO raw.auxen_leads {cols}, first_response_date) VALUES ('TL-9004', '2026-03-01', 'referral', {vals}, false, 'open', 'h', 't', '2026-02-01')")
    execute(f"INSERT INTO raw.auxen_leads {cols}) VALUES ('TL-9005', '2026-03-01', 'referral', {vals}, true, 'open', 'h', 't')")
    execute(f"INSERT INTO raw.auxen_leads {cols}, outcome_date) VALUES ('TL-9006', '2026-03-01', 'referral', {vals}, false, 'won', 'h', 't', '2026-03-05')")
    execute(f"INSERT INTO raw.auxen_leads {cols}, client_type) VALUES ('TL-9007', '2026-03-01', 'referral', {vals}, false, 'open', 'h', 't', 'weird')")
    execute("INSERT INTO raw.auxen_posts (post_id, publish_datetime, format, reach, saves, shares, row_hash, source_file) "
            "VALUES ('IG-9001', '2026-03-01 10:00', 'reel', 100, 80, 30, 'h', 't')")
    build()
    with pytest.raises(DataQualityError) as err:
        checks.run_all(7)
    assert failed_ids(7) >= {"DQ-02", "DQ-03", "DQ-04", "DQ-05", "DQ-07", "DQ-12"}
    st = stored(7)
    assert "TL-9003" in st["DQ-03"]["detail"] and "TL-9004" in st["DQ-04"]["detail"] and "TL-9005" in st["DQ-05"]["detail"]
    assert "TL-9006" in st["DQ-07"]["detail"] and "IG-9001" in st["DQ-12"]["detail"]
    assert "client_type: weird" in st["DQ-02"]["detail"]
    for check_id in ("R-02", "R-03", "R-04", "DQ-10", "R-09"):
        assert st[check_id]["passed"], check_id
    assert "DQ-03" in str(err.value) and "6 errors" in str(err.value)
    assert scalar("SELECT open_dq_errors FROM mart.v_pipeline_health") == 6   # the monitoring view sees them


def test_orphan_ids_in_raw_data_are_caught(tmp_path):
    write_auxen(tmp_path)
    with get_engine().begin() as conn:
        conn.execute(text("SET LOCAL session_replication_role = replica"))   # lets the test bypass the foreign key on purpose
        conn.execute(text("INSERT INTO raw.auxen_projects (project_id, lead_id, service_type, revenue_inr, row_hash, source_file) "
                          "VALUES ('TP-9001', 'TL-NOPE', 'web_dev', 100, 'h', 't')"))
    build()
    with pytest.raises(DataQualityError):
        checks.run_all(1)
    assert "TP-9001" in stored(1)["DQ-10"]["detail"] and not stored(1)["DQ-10"]["passed"]


def test_warnings_and_notes_have_their_own_checks(tmp_path):
    write_csv(tmp_path, LEADS, [lead(1, proposal_sent_date="2026-01-20")])
    write_csv(tmp_path, PROJECTS, [
        project(1, lead_id="", client_id="TC-001", revenue_inr="0"),
        project(2, lead_id="", client_id="TC-002", revenue_inr="1000"),
    ])
    write_csv(tmp_path, COSTS, [cost(2, software_cost_inr="2000")])
    write_csv(tmp_path, POSTS, [post(1, experiment_id="EXP-001", style_variant="none")])
    assert not ingest_all(1, tmp_path).aborted
    build()
    checks.run_all(1)
    st = stored(1)
    assert st["DQ-06"]["failing_rows"] == 1 and "TL-0001" in st["DQ-06"]["detail"]      # proposal without qualified
    assert st["DQ-08"]["failing_rows"] == 1 and "TP-0001" in st["DQ-08"]["detail"]      # revenue zero
    assert st["DQ-13"]["failing_rows"] == 1 and "TIG-0001" in st["DQ-13"]["detail"]     # experiment post without a variant
    assert st["DQ-19"]["failing_rows"] == 1 and "TP-0002" in st["DQ-19"]["detail"]      # cost above revenue
    assert st["DQ-19"]["severity"] == "info" and st["DQ-06"]["severity"] == "warn"


def test_reconciliation_catches_facts_that_drift_from_raw(tmp_path):
    write_auxen(tmp_path)
    build()
    execute("DELETE FROM mart.fact_lead WHERE lead_id = 'TL-0001'")
    execute("UPDATE mart.fact_project SET revenue_inr = revenue_inr + 1 WHERE project_id = 'TP-0001'")
    with pytest.raises(DataQualityError):
        checks.run_all(1)
    st = stored(1)
    assert st["R-02"]["failing_rows"] == 1 and "raw 4 vs fact 3" in st["R-02"]["detail"]
    assert not st["R-03"]["passed"]
    assert not st["R-09"]["passed"] and "fact_lead_stage.lead_id" in st["R-09"]["detail"]


def test_a_missing_dimension_row_is_an_orphan(tmp_path):
    write_auxen(tmp_path)
    build()
    execute("DELETE FROM mart.dim_client WHERE client_id = 'TC-001'")
    with pytest.raises(DataQualityError):
        checks.run_all(1)
    st = stored(1)
    assert st["R-09"]["failing_rows"] == 3       # one lead and two projects of that client
    assert "fact_lead.client_key" in st["R-09"]["detail"] and "fact_project.client_key" in st["R-09"]["detail"]


def test_retail_checks_pass_on_clean_data_and_catch_tampering(tmp_path):
    write_auxen(tmp_path)
    ingest_retail(1, retail_folder(tmp_path))
    build()
    summary = checks.run_all(1)
    assert len(summary.results) == 30
    st = stored(1)
    for check_id in ("DQ-16", "DQ-17", "R-06", "R-07", "R-09b"):
        assert st[check_id]["passed"], check_id
    execute("UPDATE mart.fact_sales_line SET line_amount = line_amount + 1 WHERE line_id = (SELECT MIN(line_id) FROM mart.fact_sales_line)")
    execute("UPDATE staging.stg_retail_lines SET line_class = 'mystery' WHERE line_id = (SELECT MAX(line_id) FROM staging.stg_retail_lines)")
    with pytest.raises(DataQualityError):
        checks.run_all(2)
    st = stored(2)
    assert not st["R-07"]["passed"] and not st["R-06"]["passed"]
    assert st["DQ-16"]["failing_rows"] == 1 and "mystery" in st["DQ-16"]["detail"]


def test_retail_date_range_warning(tmp_path, monkeypatch):
    write_auxen(tmp_path)
    ingest_retail(1, retail_folder(tmp_path))
    build()
    cfg = yaml.safe_load(retail.COLUMNS_PATH.read_text(encoding="utf-8"))
    cfg["expected_date_range"] = {"start": "2010-01-01", "end": "2010-12-31"}
    narrow = tmp_path / "retail_columns.yaml"
    narrow.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    monkeypatch.setattr(retail, "COLUMNS_PATH", narrow)
    checks.run_all(1)
    r = stored(1)["DQ-17"]
    assert r["severity"] == "warn" and r["failing_rows"] == 12 and "2009-12-01 to 2010-12-03" in r["detail"]


def test_dq_refuses_to_run_before_the_marts_exist(tmp_path):
    write_auxen(tmp_path)
    build()
    execute("DROP TABLE mart.fact_lead CASCADE")
    with pytest.raises(DataQualityError, match="build-marts"):
        checks.run_all(1)


def test_dq_step_through_the_pipeline(tmp_path):
    write_auxen(tmp_path)
    build()
    assert main(["dq"]) == 0
    run = rows("SELECT status, message FROM ops.pipeline_run WHERE step = 'dq' ORDER BY run_id DESC LIMIT 1")[0]
    assert run["status"] == "success" and run["message"].startswith("25 checks")
    execute("INSERT INTO raw.auxen_leads (lead_id, created_date, source, lead_type, service_interest, qualified_flag, outcome, row_hash, source_file) "
            "VALUES ('TL-9003', '2026-03-01', 'referral', 'inbound', 'web_dev', false, 'lost', 'h', 't')")
    build()
    assert main(["dq"]) == 1
    run = rows("SELECT status, message FROM ops.pipeline_run WHERE step = 'dq' ORDER BY run_id DESC LIMIT 1")[0]
    assert run["status"] == "failed" and "DQ-03" in run["message"]


def test_recovery_after_a_crash_in_the_middle_of_a_load(tmp_path, monkeypatch):   # T-10
    write_good_set(tmp_path)
    monkeypatch.setattr(auxen_files, "AUXEN_DIR", tmp_path)
    real_upsert, calls = db.upsert_df, {"n": 0}

    def crash_on_the_second_file(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("injected crash")
        return real_upsert(*args, **kwargs)

    monkeypatch.setattr(db, "upsert_df", crash_on_the_second_file)
    assert main(["ingest-auxen"]) == 1
    failed = rows("SELECT status, message FROM ops.pipeline_run WHERE step = 'ingest-auxen'")[0]
    assert failed["status"] == "failed" and "injected crash" in failed["message"]
    assert scalar("SELECT count(*) FROM raw.auxen_leads") == 3        # the first file was saved completely
    assert scalar("SELECT count(*) FROM raw.auxen_projects") == 0     # the second file left nothing behind
    assert scalar("SELECT count(*) FROM ops.file_load_log") == 1

    monkeypatch.setattr(db, "upsert_df", real_upsert)
    assert main(["ingest-auxen"]) == 0                                # the re-run finishes the job
    assert [r["status"] for r in rows("SELECT status FROM ops.pipeline_run WHERE step = 'ingest-auxen' ORDER BY run_id")] == ["failed", "success"]
    assert "auxen_leads.csv: skipped (unchanged file)" in rows("SELECT message FROM ops.pipeline_run WHERE step = 'ingest-auxen' ORDER BY run_id DESC")[0]["message"]
    assert [scalar(f"SELECT count(*) FROM raw.{t}") for t in ("auxen_leads", "auxen_projects", "auxen_project_costs", "auxen_posts")] == [3, 1, 1, 1]
    assert scalar("SELECT count(*) FROM ops.file_load_log") == 4
    assert scalar("SELECT count(*) FROM ops.file_load_log WHERE rows_in_file <> rows_inserted + rows_updated + rows_unchanged + rows_rejected") == 0


def test_init_db_marks_a_run_that_never_finished_as_failed():
    execute("INSERT INTO ops.pipeline_run (step, status) VALUES ('ingest-auxen', 'running')")
    assert main(["init-db"]) == 0
    row = rows("SELECT status, message FROM ops.pipeline_run WHERE step = 'ingest-auxen'")[0]
    assert row["status"] == "failed" and "still running" in row["message"]
