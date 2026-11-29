"""Stage 9 tests: indexes, the materialised view and the performance script (blueprint T-20). Data is SYNTHETIC."""
import pytest
from sqlalchemy import text

from auxen_growth import db
from auxen_growth.analytics import perf
from auxen_growth.db import get_engine
from auxen_growth.ingest.retail import ingest_retail
from auxen_growth.transform import marts
from test_stage6 import build, retail_folder, write_auxen

pytestmark = pytest.mark.usefixtures("clean_db")

ALL_INDEXES = {"ix_fact_lead_created", "ix_fact_lead_channel", "ix_fact_project_service", "ix_fact_post_date",
               "ix_sales_customer", "ix_sales_product", "ix_sales_date", "ix_sales_invoice", "ix_raw_retail_invoice"}


def index_names():
    with get_engine().connect() as conn:
        return {r[0] for r in conn.execute(text(
            "SELECT indexname FROM pg_indexes WHERE schemaname IN ('mart', 'raw') AND indexname LIKE 'ix\\_%'"))}


def scalar(sql):
    with get_engine().connect() as conn:
        return conn.execute(text(sql)).scalar()


def prepare(tmp_path):
    write_auxen(tmp_path)
    ingest_retail(1, retail_folder(tmp_path))
    build()


def test_build_creates_all_nine_indexes_and_can_run_twice(tmp_path):
    prepare(tmp_path)
    assert ALL_INDEXES <= index_names()
    db.run_sql_file(marts.SQL_DIR / "11_indexes.sql")          # safe to repeat
    db.run_sql_file(marts.SQL_DIR / "11a_indexes_retail.sql")
    assert ALL_INDEXES <= index_names()


def test_materialised_view_matches_the_plain_view(tmp_path):
    prepare(tmp_path)
    assert scalar("SELECT count(*) FROM mart.mv_retail_monthly_revenue") == scalar("SELECT count(*) FROM mart.v_retail_monthly_revenue") == 13
    assert scalar("SELECT count(*) FROM (SELECT * FROM mart.v_retail_monthly_revenue EXCEPT SELECT * FROM mart.mv_retail_monthly_revenue) x") == 0


def test_retail_indexes_and_matview_disappear_without_retail_data(tmp_path):
    prepare(tmp_path)
    with get_engine().begin() as conn:
        conn.execute(text("DROP TABLE staging.stg_retail_lines"))
    build()
    assert scalar("SELECT to_regclass('mart.mv_retail_monthly_revenue') IS NULL") is True
    assert not ({"ix_sales_customer", "ix_sales_invoice"} & index_names())
    assert {"ix_fact_lead_created", "ix_fact_post_date"} <= index_names()


def test_cases_are_read_from_the_sql_file():
    cases = perf.parse_cases(perf.CASES_PATH.read_text(encoding="utf-8"))
    assert [c["id"] for c in cases] == ["P1", "P2", "P3", "L1", "L2", "L3"]
    assert cases[0]["title"] == "Cohort retention" and cases[0]["sql"] == "SELECT * FROM mart.v_retail_cohort_retention"
    assert all("--" not in c["sql"] for c in cases)
    assert "{{CUSTOMER_KEY}}" in cases[3]["sql"] and "{{INVOICE_NO}}" in cases[5]["sql"]


def test_parameters_come_from_the_data(tmp_path):
    prepare(tmp_path)
    with get_engine().connect() as conn:
        params = perf.choose_params(conn)
    assert scalar(f"SELECT count(*) FROM mart.dim_customer WHERE customer_key = {params['{{CUSTOMER_KEY}}']}") == 1
    assert scalar(f"SELECT count(*) FROM mart.fact_invoice WHERE invoice_no = '{params['{{INVOICE_NO}}']}'") == 1
    assert params["{{DATE_FROM}}"] in ("20091201", "20101201") and params["{{DATE_TO}}"] in ("20091231", "20101231")


@pytest.mark.parametrize("before,after,expected", [
    (1000, 100, "10.0x faster"), (100, 1000, "10.0x slower"), (100, 90, "no meaningful change"),
    (3, 1, "too fast to tell (both under 5 ms)"), (5000, 1, "over 1,000x faster"), (120, 100, "no meaningful change"), (150, 100, "1.5x faster")])
def test_verdict_never_overclaims(before, after, expected):
    assert perf.verdict(before, after) == expected


def test_plan_summary_lists_node_types_and_indexes():
    sample = [{"Execution Time": 12.5, "Plan": {"Node Type": "Aggregate", "Shared Hit Blocks": 7, "Plans": [
        {"Node Type": "Bitmap Heap Scan", "Plans": [{"Node Type": "Bitmap Index Scan", "Index Name": "ix_sales_date"}]}]}}]
    s = perf.summarise_plan(sample)
    assert s["ms"] == 12.5 and s["nodes"] == ["Aggregate", "Bitmap Heap Scan", "Bitmap Index Scan"]
    assert s["indexes"] == ["ix_sales_date"] and s["hit"] == 7 and s["read"] == 0


def test_benchmark_writes_a_report_with_before_and_after_timings(tmp_path):   # T-20
    prepare(tmp_path)
    report = tmp_path / "performance_report.md"
    result = perf.run_benchmark(runs=2, report_path=report)
    assert set(result["before"]) == set(result["after"]) == {"P1", "P2", "P3", "L1", "L2", "L3"}
    for case_id, before in result["before"].items():
        assert len(before["times"]) == 2 and before["median"] > 0 and before["plan_text"]
        assert not set(before["indexes"]) & set(perf.RETAIL_INDEXES)      # the indexes really were gone
        assert result["after"][case_id]["plan_text"]
    text_out = report.read_text(encoding="utf-8")
    for needle in ("# Performance report", "Before (ms)", "After (ms)", "P1 Cohort retention", "P3 Monthly revenue",
                   "Materialised view", "A resume line you can defend"):
        assert needle in text_out
    assert ALL_INDEXES <= index_names()                                  # restored at the end
    assert result["matview"]["stored"]["median"] > 0


def test_benchmark_refuses_without_retail_marts():
    with get_engine().begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS mart.fact_invoice, mart.fact_sales_line, mart.dim_product, mart.dim_customer, "
                          "mart.dim_country, mart.retail_rfm, mart.rfm_segment_rules CASCADE"))
    with pytest.raises(perf.PerfError, match="build-marts"):
        perf.run_benchmark(runs=1, report_path="unused.md")
