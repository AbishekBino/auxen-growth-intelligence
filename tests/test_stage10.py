"""Stage 10 tests: the SQL portfolio (44 queries) and its ports. Data is SYNTHETIC; expected numbers are worked out by hand."""
from decimal import Decimal
from datetime import date

import pytest
from sqlalchemy import text

from auxen_growth.analytics import portfolio, ports
from auxen_growth.db import get_engine
from auxen_growth.ingest.auxen_files import ingest_all
from auxen_growth.ingest.contracts import LEADS
from auxen_growth.ingest.retail import ingest_retail
from test_stage4 import lead, write_csv
from test_stage6 import build, retail_folder, write_auxen

FILES = {"01_basic_filtering_aggregation.sql": range(1, 5), "02_joins_and_relationships.sql": range(5, 9),
         "03_funnel_conversion.sql": range(9, 14), "04_cohort_retention.sql": range(14, 18),
         "05_window_functions.sql": range(18, 25), "06_pareto_revenue_analysis.sql": range(25, 29),
         "07_month_over_month_growth.sql": range(29, 33), "08_data_quality_queries.sql": range(33, 38),
         "09_business_case_queries.sql": range(38, 41), "10_interview_practice_queries.sql": range(41, 45)}


# ---------- structure (no database needed) ----------

def test_forty_four_queries_in_ten_files_with_the_blueprint_layout():
    blocks = portfolio.load_all()
    assert [b["id"] for b in blocks] == [f"Q{n:02d}" for n in range(1, 45)]
    for file_name, numbers in FILES.items():
        assert [b["id"] for b in blocks if b["file"] == file_name] == [f"Q{n:02d}" for n in numbers], file_name


def test_every_block_has_the_five_headers_a_known_track_and_techniques():
    for b in portfolio.load_all():
        assert set(b["headers"]) == set(portfolio.FIELDS) and b["columns"] and b["sql"].upper().lstrip().startswith(("SELECT", "WITH"))
        assert b["track"] in ("Auxen", "Retail", "Both") and b["techniques"]


def test_a_block_with_a_missing_header_is_named_in_the_error(tmp_path):
    bad = tmp_path / "01_bad.sql"
    bad.write_text("-- Q99 | Track: Auxen | Techniques: none\n-- Business question: x\nSELECT 1;\n", encoding="utf-8")
    with pytest.raises(portfolio.PortfolioError, match="Q99"):
        portfolio.parse_blocks(bad)


def test_readme_index_is_up_to_date():
    assert portfolio.README_PATH.read_text(encoding="utf-8") == portfolio.render_index(portfolio.load_all())


def test_ports_exist_for_exactly_the_five_queries_and_keep_the_columns():
    originals = {b["id"]: b for b in portfolio.load_all()}
    for path in (ports.MYSQL_PORTS_PATH, ports.SQLSERVER_PORTS_PATH):
        blocks = portfolio.parse_blocks(path)
        assert tuple(b["id"] for b in blocks) == portfolio.PORTED
        for b in blocks:
            assert b["columns"] == originals[b["id"]]["columns"]
    assert "NOT executed" in ports.SQLSERVER_PORTS_PATH.read_text(encoding="utf-8")


def test_ported_queries_parse_with_the_target_grammar():
    sqlglot = pytest.importorskip("sqlglot")
    for path, dialect in ((ports.MYSQL_PORTS_PATH, "mysql"), (ports.SQLSERVER_PORTS_PATH, "tsql")):
        for b in portfolio.parse_blocks(path):
            assert sqlglot.parse_one(b["sql"], dialect=dialect) is not None, f"{b['id']} ({dialect})"


# ---------- running the queries ----------

@pytest.fixture
def warehouse(tmp_path, clean_db):
    write_auxen(tmp_path)
    ingest_retail(1, retail_folder(tmp_path))
    build()
    return tmp_path


def result(qid):
    block = next(b for b in portfolio.load_all() if b["id"] == qid)
    cols, rows = portfolio.run_query(block)
    return [dict(zip(cols, r)) for r in rows]


def test_all_44_queries_run_and_return_the_promised_columns(warehouse):
    results = portfolio.check_all(portfolio.load_all())
    assert [r["problem"] for r in results if not r["ok"]] == []
    text_out = portfolio.render_results(portfolio.load_all(), results)
    assert "## Q01" in text_out and "## Q44" in text_out


def test_auxen_queries_give_the_hand_worked_answers(warehouse):
    q1 = {r["source"]: r for r in result("Q01")}
    assert (q1["referral"]["leads"], q1["referral"]["open"], q1["whatsapp"]["won"]) == (1, 1, 1)
    assert [(r["month"], r["leads"]) for r in result("Q02")] == [(date(2026, 1, 1), 4)]
    assert [r["project_id"] for r in result("Q04")] == ["TP-0002", "TP-0001", "TP-0004", "TP-0003"]
    assert {r["source"]: (r["projects"], r["revenue_inr"]) for r in result("Q05")} == {
        "whatsapp": (1, 25000), "instagram_dm": (1, 40000)}
    assert result("Q06") == []
    assert [r["lead_id"] for r in result("Q07")] == ["TL-0004"]                       # won, but no proposal date
    (q8,) = result("Q08")
    assert (q8["clients"], q8["repeat_clients"], q8["repeat_rate_pct"]) == (3, 1, Decimal("33.3"))
    q9 = [(r["stage"], r["leads"], r["pct_of_all_leads"]) for r in result("Q09")]
    assert q9 == [("lead", 4, Decimal("100.0")), ("qualified", 1, Decimal("25.0")), ("proposal", 1, Decimal("25.0")),
                  ("won", 2, Decimal("50.0")), ("lost", 1, Decimal("25.0"))]
    q12 = {r["stage"]: r for r in result("Q12")}
    assert (q12["qualified"]["dropped"], q12["proposal"]["conversion_pct"]) == (3, Decimal("100.0"))
    assert q12["won"]["dropped"] == -1 and q12["won"]["conversion_pct"] == Decimal("200.0")   # more won than proposals: a data contradiction
    (q13,) = result("Q13")
    assert (q13["leads"], q13["won"], q13["decided"], q13["win_rate_pct"], q13["decided_win_rate_pct"]) == (
        4, 2, 3, Decimal("50.0"), Decimal("66.7"))
    assert [(r["source"], r["revenue_inr"], r["revenue_rank"], r["revenue_dense_rank"]) for r in result("Q18")] == [
        ("instagram_dm", 40000, 1, 1), ("whatsapp", 25000, 2, 2), ("cold_outreach", 0, 3, 3), ("referral", 0, 3, 3)]
    assert sorted(r["client_id"] for r in result("Q19")) == ["TC-001", "TC-002"]
    assert [(r["month"], r["running_revenue_inr"]) for r in result("Q20")] == [(date(2026, 2, 1), 25000), (date(2026, 3, 1), 80000)]
    (q24,) = result("Q24")
    assert (q24["mean_revenue_inr"], q24["median_revenue_inr"], q24["p90_revenue_inr"]) == (
        Decimal("20000.00"), Decimal("17500.00"), Decimal("35500.00"))
    assert {r["service"]: r["share_pct"] for r in result("Q28")} == {
        "ai_automation": Decimal("50.0"), "graphic_design": Decimal("31.3"), "web_dev": Decimal("12.5"), "other": Decimal("6.3")}
    assert [(r["month"], r["mom_pct"]) for r in result("Q32")] == [(date(2026, 2, 1), None), (date(2026, 3, 1), Decimal("120.0"))]
    q40 = {r["source"]: r["median_days_to_close"] for r in result("Q40")}
    assert q40 == {"whatsapp": Decimal("22.0"), "instagram_dm": Decimal("50.0")}
    assert [(r["source"], r["revenue_inr"]) for r in result("Q41")] == [("whatsapp", 25000)]   # second highest, no LIMIT


def test_queries_agree_with_the_views_built_in_stage_7(warehouse):
    views = lambda sql: [dict(r) for r in get_engine().connect().execute(text(sql)).mappings()]
    assert {r["source"]: (r["leads"], r["qualified"], r["proposals"], r["won"], r["win_rate_pct"]) for r in result("Q10")} == {
        r["channel_code"]: (r["leads"], r["qualified"], r["proposals"], r["won"], r["win_rate_pct"])
        for r in views("SELECT * FROM mart.v_funnel_by_channel")}
    assert [(r["cohort_month"], r["leads"], r["won_30d"], r["won_60d"], r["won_90d"]) for r in result("Q14")] == [
        (r["cohort_month"], r["leads"], r["won_30d"], r["won_60d"], r["won_90d"]) for r in views("SELECT * FROM mart.v_cohort_win_rate")]
    assert [(r["cohort_month"], r["month_index"], r["cohort_size"], r["active_customers"], r["retention_pct"]) for r in result("Q15")] == [
        tuple(r.values()) for r in views("SELECT cohort_month, month_index, cohort_size, active_customers, retention_pct "
                                         "FROM mart.v_retail_cohort_retention ORDER BY 1, 2")]
    assert [tuple(r.values()) for r in result("Q23")] == [tuple(r.values()) for r in views(
        "SELECT customer_key, recency_days, frequency, monetary, r_score, f_score, m_score FROM mart.retail_rfm ORDER BY 1")]
    assert [(r["customer_key"], r["revenue"], r["abc_class"]) for r in result("Q26")] == [
        (r["entity_key"], round(r["revenue"], 2), r["abc_class"]) for r in views(
            "SELECT * FROM mart.v_retail_pareto_customers ORDER BY revenue DESC, entity_key")]
    assert {r["service"]: (r["projects"], r["revenue_inr"], r["gross_profit_inr"], r["gross_margin_pct"], r["effective_hourly_rate_inr"])
            for r in result("Q39")} == {r["service_code"]: (r["projects"], r["revenue_inr"], r["gross_profit_inr"], r["gross_margin_pct"],
                                                           r["effective_hourly_rate_inr"]) for r in views("SELECT * FROM mart.v_service_profitability")}
    assert {r["source"]: (r["cost_per_won_inr"], r["cac_new_client_inr"], r["revenue_inr"]) for r in result("Q38")} == {
        r["channel_code"]: (r["cost_per_won_inr"], r["cac_new_client_inr"], r["revenue_inr"]) for r in views("SELECT * FROM mart.v_channel_scorecard")}
    assert [(r["revenue_inr"], r["cum_share"], r["client_pct"]) for r in result("Q25")] == [
        (r["revenue_inr"], r["cum_share"], r["client_pct"]) for r in views("SELECT * FROM mart.v_client_concentration ORDER BY revenue_inr DESC, client_key")]


def test_retail_queries_give_the_hand_worked_answers(warehouse):
    (q16,) = result("Q16")
    assert (q16["customers"], q16["repeat_customers"], q16["repeat_rate_pct"]) == (3, 2, Decimal("66.7"))
    q17 = {(r["cohort_month"], r["month_index"]): (r["revenue"], r["revenue_retention_pct"]) for r in result("Q17")}
    assert q17 == {(date(2009, 12, 1), 0): (Decimal("177.15"), Decimal("100.0")), (date(2010, 12, 1), 0): (Decimal("127.44"), Decimal("100.0"))}
    assert [(r["month"], r["net_revenue"], r["mom_pct"]) for r in result("Q29")] == [
        (date(2009, 12, 1), Decimal("180.10"), None), (date(2010, 12, 1), Decimal("125.34"), Decimal("-30.4"))]
    assert [r["yoy_pct"] for r in result("Q30")] == [None, Decimal("-30.4")]
    assert [r["ytd_revenue"] for r in result("Q31")] == [Decimal("180.10"), Decimal("125.34")]
    q27 = result("Q27")
    assert len(q27) == 7 and (q27[0]["stock_code"], q27[0]["revenue"], q27[0]["abc_class"]) == ("22041", Decimal("107.10"), "A")
    q36 = {r["line_class"]: (r["line_count"], r["negative_quantity"], r["missing_customer"]) for r in result("Q36")}
    assert q36["sale"] == (8, 1, 1) and q36["return"] == (2, 2, 0) and q36["excluded_duplicate"][0] == 2
    assert all(r["difference"] == 0 for r in result("Q37")) and len(result("Q37")) == 3
    assert result("Q43") == []                                  # nobody bought in all of the last three months
    (q44,) = result("Q44")
    assert (q44["orders"], q44["mean_order_value"], q44["median_order_value"], q44["mean_minus_median"]) == (
        6, Decimal("54.78"), Decimal("25.47"), Decimal("29.31"))
    columns = scalar_columns("raw.auxen_leads")
    assert {r["column_name"] for r in result("Q35")} == set(columns)


def scalar_columns(table):
    schema, name = table.split(".")
    with get_engine().connect() as conn:
        return [r[0] for r in conn.execute(text(
            "SELECT column_name FROM information_schema.columns WHERE table_schema = :s AND table_name = :t"), {"s": schema, "t": name})]


def test_gaps_in_monthly_leads_are_handled_as_described(tmp_path, clean_db):
    write_csv(tmp_path, LEADS, [lead(1), lead(2), lead(3, created_date="2026-02-15"), lead(4, created_date="2026-02-15"),
                                lead(5, created_date="2026-02-15"), lead(6, created_date="2026-04-20")])
    assert not ingest_all(1, tmp_path).aborted
    build()
    assert [(r["month"], r["leads"], r["previous_month_leads"], r["change"], r["change_pct"]) for r in result("Q22")] == [
        (date(2026, 1, 1), 2, None, None, None), (date(2026, 2, 1), 3, 2, 1, Decimal("50.0")),
        (date(2026, 4, 1), 1, 3, -2, Decimal("-66.7"))]          # March has no leads, so April is compared with February
    assert [r["leads_3m_avg"] for r in result("Q21")] == [Decimal("2.0"), Decimal("2.5"), Decimal("2.0")]
    assert [(r["streak_start"], r["streak_end"], r["growth_months"]) for r in result("Q42")] == [(date(2026, 1, 1), date(2026, 2, 1), 1)]


def test_duplicate_and_date_logic_queries_catch_planted_problems(tmp_path, clean_db):
    write_csv(tmp_path, LEADS, [lead(1), lead(2), lead(3, source="whatsapp", outcome="lost", outcome_date="2026-02-01")])
    assert not ingest_all(1, tmp_path).aborted
    with get_engine().begin() as conn:   # same date, source, service and client: a likely duplicate; and a date in the wrong order
        conn.execute(text("UPDATE raw.auxen_leads SET outcome_date = DATE '2026-01-01' WHERE lead_id = 'TL-0003'"))
    build()
    dupes = result("Q33")
    assert len(dupes) == 1 and dupes[0]["copies"] == 2 and dupes[0]["lead_ids"] == "TL-0001, TL-0002"
    assert [(r["record_id"], r["problem"]) for r in result("Q34")] == [("TL-0003", "outcome_date before created_date")]


# ---------- the MySQL ports ----------

def test_mysql_ports_return_the_same_rows_as_postgresql(warehouse):
    try:
        conn = ports.connect_mysql("auxen_ports_test")
    except ports.PortsError:
        pytest.skip("MySQL is not running (start it with: docker compose --profile ports up -d)")
    ports.copy_tables(conn)
    results = ports.compare_ports(conn)
    assert [r["id"] for r in results] == list(portfolio.PORTED)
    assert [r for r in results if not r["match"]] == []
