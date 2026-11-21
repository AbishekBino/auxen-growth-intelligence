"""Stage 5 tests (blueprint T-11 and R-06). The retail file here is SYNTHETIC (invented, tiny, same structure)."""
import csv
from datetime import datetime

import pytest
from openpyxl import Workbook
from sqlalchemy import text

from auxen_growth.db import get_engine
from auxen_growth.ingest import retail
from auxen_growth.ingest.retail import RetailFileError, ingest_retail, profile_markdown
from auxen_growth.pipeline import main

pytestmark = pytest.mark.usefixtures("clean_db")

HEADER = ["Invoice", "StockCode", "Description", "Quantity", "InvoiceDate", "Price", "Customer ID", "Country"]
UK = "United Kingdom"


def d(day, hour=8, month=12, year=2009):
    return datetime(year, month, day, hour, 0)


ROW_2 = (489434, "79323P", "PINK CHERRY LIGHTS", 12, d(1, 7), 6.75, 13085, UK)
SHEET_1 = [
    (489434, 85048, "M LIGHTS", 12, d(1, 7), 6.95, 13085, UK),          # sale
    ROW_2,                                                               # sale
    ROW_2,                                                               # exact duplicate in the same sheet
    (489435, 22350, "CAT BOWL", 12, d(1, 8), 2.55, 13085.0, UK),         # sale (customer id arrives as a float)
    (489436, "POST", "POSTAGE", 1, d(2, 9), 18.0, 12346, "France"),      # non-product
    (489437, 21232, "TRINKET BOX", 24, d(2, 10), 0, None, UK),           # invalid price (zero)
    ("C489438", 22064, "POT", -2, d(3, 11), 1.65, 13085, UK),            # return
    (489439, 21871, "MUG", 5, d(3, 12), 1.25, None, UK),                 # sale, no customer
    (489440, 21523, "DOORMAT", -3, d(4, 8), 5.95, 14000, UK),            # sale with negative quantity
    ("A489441", "B", "Adjust bad debt", 1, d(4, 9), -100.5, None, UK),   # non-product (stock code has no digit)
    (489442, "M", "Manual", 1, d(4, 10), 5.0, 12346, UK),                # non-product
]
SHEET_2 = [
    (489434, 85048, "M LIGHTS", 12, d(1, 7), 6.95, 13085, UK),          # duplicate of a line in sheet 1
    (500001, 22041, "RECORD FRAME", 48, d(1, 8, 12, 2010), 2.1, 17850, UK),
    (500002, "84029E", "KNITTED", 6, d(1, 8, 12, 2010), 3.39, 17850, UK),
    ("C500003", 22041, "RECORD FRAME", -1, d(2, 9, 12, 2010), 2.1, 17850, UK),   # return
    (500004, 21232, "TRINKET", 2, d(2, 10, 12, 2010), -1.0, 17850, UK),          # invalid price (negative)
]
SHEET_2.append((500005, 22041, None, 3, d(3, 9, 12, 2010), 2.1, 17850, None))  # empty description and country
EXPECTED = {"excluded_duplicate": 2, "excluded_non_product": 3, "excluded_invalid_price": 2, "return": 2, "sale": 8}


def write_book(folder, sheets, header=HEADER):
    wb = Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        ws.append(header)
        for r in rows:
            ws.append(list(r))
    wb.save(folder / "online_retail_II.xlsx")


def write_good_book(folder):
    write_book(folder, {"Year 2009-2010": SHEET_1, "Year 2010-2011": SHEET_2})


def scalar(sql):
    with get_engine().connect() as conn:
        return conn.execute(text(sql)).scalar()


def log_row(prefix):
    with get_engine().connect() as conn:
        rows = conn.execute(text("SELECT issue, rows_affected, rows_before, rows_after FROM ops.cleaning_log "
                                 "WHERE dataset = 'retail' AND issue LIKE :p"), {"p": prefix + "%"}).all()
    assert len(rows) == 1, prefix
    return rows[0]


def test_full_load_classifies_every_line_and_logs_measured_counts(tmp_path):  # T-11 and R-06
    write_good_book(tmp_path)
    result = ingest_retail(1, tmp_path)
    assert result.status == "loaded"
    assert scalar("SELECT count(*) FROM raw.retail_transactions") == 17
    with get_engine().connect() as conn:
        classes = dict(conn.execute(text("SELECT line_class, count(*) FROM staging.stg_retail_lines GROUP BY 1")).all())
        sheets = dict(conn.execute(text("SELECT source_sheet, count(*) FROM raw.retail_transactions GROUP BY 1")).all())
    assert classes == EXPECTED and sum(classes.values()) == 17
    assert sheets == {"Year 2009-2010": 11, "Year 2010-2011": 6}
    assert scalar("SELECT customer_id FROM raw.retail_transactions WHERE invoice_no = '489435'") == "13085"
    assert scalar("SELECT stock_code FROM raw.retail_transactions WHERE invoice_no = '500001'") == "22041"
    # empty cells must be stored as real NULLs, never as the text 'nan'
    assert scalar("SELECT customer_id IS NULL FROM raw.retail_transactions WHERE invoice_no = '489439'") is True
    assert scalar("SELECT description IS NULL AND country IS NULL FROM raw.retail_transactions WHERE invoice_no = '500005'") is True
    assert scalar("SELECT count(*) FROM raw.retail_transactions WHERE lower(customer_id) = 'nan' OR lower(description) = 'nan' OR lower(country) = 'nan'") == 0

    assert log_row("exact duplicate")[1:] == (2, 17, 15)
    assert log_row("   of which")[1] == 1
    nonprod = log_row("non-product")
    assert nonprod[1:] == (3, 15, 12) and "POST (1)" in nonprod[0]
    assert log_row("price missing")[1:] == (2, 12, 10)
    assert log_row("cancellations")[1] == 2
    assert log_row("lines without a customer")[1] == 1
    assert log_row("negative quantity")[1] == 1
    for unreadable in ("quantity not readable", "price not readable", "date not readable"):
        assert log_row(unreadable)[1] == 0
    # net revenue of sale + return lines, worked out by hand for the invented data
    assert float(scalar("SELECT round(sum(line_amount), 2) FROM staging.stg_retail_lines "
                        "WHERE line_class IN ('sale', 'return')")) == 305.44
    assert scalar("SELECT rows_in_file FROM ops.file_load_log") == 17


def test_unchanged_file_is_skipped(tmp_path):
    write_good_book(tmp_path)
    ingest_retail(1, tmp_path)
    assert ingest_retail(2, tmp_path).status == "skipped"
    assert scalar("SELECT count(*) FROM raw.retail_transactions") == 17


def test_changed_file_replaces_everything(tmp_path):
    write_good_book(tmp_path)
    ingest_retail(1, tmp_path)
    write_book(tmp_path, {"Year 2010-2011": SHEET_2})
    assert ingest_retail(2, tmp_path).status == "loaded"
    assert scalar("SELECT count(*) FROM raw.retail_transactions") == 6
    assert scalar("SELECT count(*) FROM staging.stg_retail_lines") == 6
    assert scalar("SELECT count(*) FROM ops.cleaning_log WHERE dataset = 'retail'") == 10  # replaced, not stacked


def test_failed_reload_keeps_the_previous_data(tmp_path):
    write_good_book(tmp_path)
    ingest_retail(1, tmp_path)
    write_book(tmp_path, {"Year 2009-2010": [r[:5] + r[6:] for r in SHEET_1]}, header=[h for h in HEADER if h != "Price"])
    with pytest.raises(RetailFileError, match="Price"):
        ingest_retail(2, tmp_path)
    assert scalar("SELECT count(*) FROM raw.retail_transactions") == 17
    assert scalar("SELECT count(*) FROM staging.stg_retail_lines") == 17


def test_csv_with_other_header_names_and_unreadable_dates(tmp_path):
    with open(tmp_path / "retail.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["InvoiceNo", "StockCode", "Description", "Quantity", "InvoiceDate", "UnitPrice", "CustomerID", "Country"])
        w.writerow(["600001", "22041", "RECORD FRAME", "2", "2011-03-01 09:30:00", "2.1", "17850", UK])
        w.writerow(["600002", "22042", "OTHER FRAME", "1", "03/01/2011 09:30", "3.0", "17850", UK])  # month or day first? never guessed
    assert ingest_retail(1, tmp_path).status == "loaded"
    assert scalar("SELECT count(*) FROM raw.retail_transactions WHERE source_sheet = 'csv'") == 2
    assert scalar("SELECT invoice_ts IS NULL FROM raw.retail_transactions WHERE invoice_no = '600002'") is True
    assert log_row("date not readable")[1] == 1


def test_missing_file_is_skipped(tmp_path):
    assert ingest_retail(1, tmp_path).status == "skipped"


def test_profile_reports_sheets_and_licence(tmp_path):
    write_good_book(tmp_path)
    ingest_retail(1, tmp_path)
    md = profile_markdown()
    assert "Year 2009-2010" in md and "CC BY 4.0" in md and "excluded_duplicate" in md


def test_pipeline_step_logs_the_run(tmp_path, monkeypatch):
    monkeypatch.setattr(retail, "RETAIL_DIR", tmp_path)
    write_good_book(tmp_path)
    assert main(["ingest-retail"]) == 0
    assert main(["ingest-retail"]) == 0
    with get_engine().connect() as conn:
        runs = conn.execute(text("SELECT status, rows_inserted FROM ops.pipeline_run WHERE step = 'ingest-retail' ORDER BY run_id")).all()
    assert runs == [("success", 17), ("skipped", None)]