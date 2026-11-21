"""Stage 4 tests (blueprint T-02 to T-07). All data here is SYNTHETIC and lives only in the test database."""
import csv

import pytest
from sqlalchemy import text

from auxen_growth.db import get_engine
from auxen_growth.ingest.auxen_files import ingest_all
from auxen_growth.ingest.contracts import COSTS, LEADS, POSTS, PROJECTS

pytestmark = pytest.mark.usefixtures("clean_db")


def lead(n, **kw):
    row = {"lead_id": f"TL-{n:04d}", "created_date": "2026-01-10", "source": "referral",
           "lead_type": "inbound", "service_interest": "web_dev", "outcome": "open"}
    return row | kw


WON = lead(2, outcome="won", outcome_date="2026-02-01", client_id="TC-001",
           qualified_flag="true", qualified_date="2026-01-15")
LOST = lead(3, outcome="lost", outcome_date="2026-02-05", lost_reason="price")


def project(n=1, **kw):
    row = {"project_id": f"TP-{n:04d}", "lead_id": "TL-0002", "client_id": "TC-001", "service_type": "web_dev",
           "start_date": "2026-02-02", "delivery_date": "2026-02-20", "revenue_inr": "25000",
           "payment_status": "paid", "estimated_hours": "20", "actual_hours": "22", "repeat_client": "false"}
    return row | kw


def cost(n=1, **kw):
    return {"project_id": f"TP-{n:04d}", "software_cost_inr": "500"} | kw


def post(n=1, **kw):
    row = {"post_id": f"TIG-{n:04d}", "publish_datetime": "2026-01-12 18:30", "format": "reel",
           "reach": "1000", "saves": "20", "shares": "10"}
    return row | kw


def write_csv(folder, contract, rows, bom=False, drop_column=None):
    cols = [c for c in contract.column_names if c != drop_column]
    with open(folder / contract.file_name, "w", encoding="utf-8-sig" if bom else "utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore", restval="", lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def write_good_set(folder):
    write_csv(folder, LEADS, [lead(1), WON, LOST])
    write_csv(folder, PROJECTS, [project()])
    write_csv(folder, COSTS, [cost()])
    write_csv(folder, POSTS, [post()])


def run(folder, run_id=1):
    return ingest_all(run_id, folder)


def scalar(sql):
    with get_engine().connect() as conn:
        return conn.execute(text(sql)).scalar()


def test_valid_files_load_and_reconcile(tmp_path):  # T-02 and T-07 (R-01)
    write_good_set(tmp_path)
    summary = run(tmp_path)
    assert not summary.aborted
    assert [r.status for r in summary.results] == ["loaded"] * 4
    assert scalar("SELECT count(*) FROM raw.auxen_leads") == 3
    assert scalar("SELECT count(*) FROM raw.auxen_projects") == 1
    assert scalar("SELECT count(*) FROM raw.auxen_project_costs") == 1
    assert scalar("SELECT count(*) FROM raw.auxen_posts") == 1
    assert scalar("SELECT count(*) FROM ops.file_load_log") == 4
    assert scalar(  # R-01: rows in the file = inserted + updated + unchanged + rejected, for every file
        "SELECT count(*) FROM ops.file_load_log "
        "WHERE rows_in_file <> rows_inserted + rows_updated + rows_unchanged + rows_rejected") == 0


# (rule, file, the bad row). Every case also carries good rows, which must still load.
RULE_CASES = [
    ("V-01", LEADS, lead(99, lead_id="")),
    ("V-02", LEADS, lead(99, source="carrier_pigeon")),
    ("V-03", LEADS, lead(99, outcome="lost")),
    ("V-04", LEADS, lead(99, outcome="lost", outcome_date="2026-01-01")),
    ("V-05", LEADS, lead(99, qualified_flag="true")),
    ("V-06", LEADS, lead(99, outcome="won", outcome_date="2026-02-01")),
    ("V-07", LEADS, lead(99, ad_spend_inr="-5")),
    ("V-08", LEADS, lead(99, created_date="17-11-2026")),
    ("V-09", PROJECTS, project(99, lead_id="TL-9999")),
    ("V-10", COSTS, cost(99)),
    ("V-11", POSTS, post(99, reach="100", saves="80", shares="30")),
    ("V-12", PROJECTS, project(99, start_date="2026-03-01", delivery_date="2026-02-01")),
]


@pytest.mark.parametrize("rule,contract,bad_row", RULE_CASES, ids=[c[0] for c in RULE_CASES])
def test_each_rule_rejects_its_bad_row_and_loads_the_rest(tmp_path, rule, contract, bad_row):  # T-03
    write_good_set(tmp_path)
    good_rows = {LEADS: [lead(1), WON, LOST], PROJECTS: [project()], COSTS: [cost()], POSTS: [post()]}
    write_csv(tmp_path, contract, good_rows[contract] + [bad_row])
    summary = run(tmp_path)
    assert not summary.aborted
    result = next(r for r in summary.results if r.file_name == contract.file_name)
    assert result.rejected == 1
    assert result.inserted == len(good_rows[contract])
    with get_engine().connect() as conn:
        rules = {r[0] for r in conn.execute(text("SELECT rule_id FROM ops.rejected_records"))}
    assert rules == {rule}


def test_duplicate_ids_in_one_file_are_all_rejected(tmp_path):  # V-01, duplicate case
    write_csv(tmp_path, LEADS, [lead(1), lead(50), lead(50, source="whatsapp")])
    result = run(tmp_path).results[0]
    assert (result.inserted, result.rejected) == (1, 2)
    assert scalar("SELECT count(*) FROM ops.rejected_records WHERE rule_id = 'V-01'") == 2


def test_rerun_of_identical_files_is_skipped(tmp_path):  # T-04
    write_good_set(tmp_path)
    run(tmp_path, run_id=1)
    second = run(tmp_path, run_id=2)
    assert [r.status for r in second.results] == ["skipped"] * 4
    assert scalar("SELECT count(*) FROM raw.auxen_leads") == 3
    assert scalar("SELECT count(*) FROM ops.file_load_log") == 4
    assert scalar("SELECT count(*) FROM ops.record_change_log") == 0


def test_changing_one_lead_updates_exactly_one_row(tmp_path):  # T-05
    write_good_set(tmp_path)
    run(tmp_path, run_id=1)
    write_csv(tmp_path, LEADS, [lead(1), WON | {"outcome": "lost", "client_id": ""}, LOST])
    result = run(tmp_path, run_id=2).results[0]
    assert (result.inserted, result.updated, result.unchanged, result.rejected) == (0, 1, 2, 0)
    with get_engine().connect() as conn:
        row = conn.execute(text("SELECT table_name, pk, changed_fields, run_id FROM ops.record_change_log")).one()
    assert row.table_name == "raw.auxen_leads" and row.pk == "TL-0002" and row.run_id == 2
    assert row.changed_fields == ["client_id", "outcome"]


def test_reverting_a_file_to_older_content_reloads_it(tmp_path):
    write_good_set(tmp_path)
    run(tmp_path, run_id=1)
    write_csv(tmp_path, LEADS, [lead(1), WON | {"outcome": "lost", "client_id": ""}, LOST])
    run(tmp_path, run_id=2)
    write_csv(tmp_path, LEADS, [lead(1), WON, LOST])  # back to the original content
    result = run(tmp_path, run_id=3).results[0]
    assert result.status == "loaded" and result.updated == 1
    assert scalar("SELECT outcome FROM raw.auxen_leads WHERE lead_id = 'TL-0002'") == "won"


def test_missing_header_column_aborts_the_file_cleanly(tmp_path):  # T-06
    write_csv(tmp_path, LEADS, [lead(1), WON], drop_column="region")
    summary = run(tmp_path)
    assert len(summary.aborted) == 1 and "region" in summary.aborted[0]
    assert scalar("SELECT count(*) FROM raw.auxen_leads") == 0
    assert scalar("SELECT count(*) FROM ops.file_load_log") == 0


def test_excel_style_file_loads(tmp_path):
    """Excel adds a hidden BOM, writes TRUE, may capitalise words, and leaves empty rows at the bottom."""
    write_csv(tmp_path, LEADS, [WON | {"outcome": "Won", "qualified_flag": "TRUE"}, {}, {}], bom=True)
    result = run(tmp_path).results[0]
    assert (result.rows_in, result.inserted, result.rejected) == (1, 1, 0)
    assert scalar("SELECT outcome FROM raw.auxen_leads") == "won"
    assert scalar("SELECT qualified_flag FROM raw.auxen_leads") is True


def test_missing_files_are_skipped_not_failed(tmp_path):
    summary = run(tmp_path)
    assert summary.status == "skipped" and not summary.aborted