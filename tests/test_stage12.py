"""Stage 12 tests: pandas cross-checks of the SQL RFM, cohort and Pareto results (T-12). Data here is SYNTHETIC.

Business question: do two independent calculations of RFM, cohorts and Pareto give the same answer?
Why it matters:    agreement is evidence that neither calculation has a bug.
How to read it:    all tests should pass. A failure names the column that differs.
"""
import numpy as np
import pandas as pd
import pytest

from auxen_growth.analytics import cohort, pareto, rfm
from auxen_growth.analytics.retail_lines import load_lines
from auxen_growth.ingest.retail import ingest_retail
from test_stage6 import build, write_auxen

pytestmark = pytest.mark.usefixtures("clean_db")


def write_synthetic_retail(folder, customers=123, seed=3):
    """About 1,000 lines over 14 months. 123 customers is deliberately NOT a multiple of 5."""
    rng = np.random.default_rng(seed)
    rows, invoice = [], 500000
    for cust in range(1, customers + 1):
        first_month = int(rng.integers(0, 10))
        for k in range(int(rng.integers(1, 6))):
            month = min(first_month + k * int(rng.integers(1, 3)), 13)
            day = int(rng.integers(1, 28))
            stamp = pd.Timestamp(2010, 1, 1) + pd.DateOffset(months=month, days=day - 1)
            invoice += 1
            for line in range(int(rng.integers(1, 4))):
                rows.append({"Invoice": str(invoice), "StockCode": f"P{int(rng.integers(1, 40)):03d}",
                             "Description": "ITEM", "Quantity": int(rng.integers(1, 9)), "InvoiceDate": stamp,
                             "Price": float(rng.integers(1, 20)), "Customer ID": 10000 + cust, "Country": "United Kingdom"})
        if cust % 9 == 0:   # a return line for some customers
            invoice += 1
            rows.append({"Invoice": f"C{invoice}", "StockCode": "P001", "Description": "ITEM", "Quantity": -1,
                         "InvoiceDate": pd.Timestamp(2010, 12, 5), "Price": 5.0, "Customer ID": 10000 + cust,
                         "Country": "United Kingdom"})
    folder.mkdir()
    pd.DataFrame(rows).to_csv(folder / "synthetic_retail.csv", index=False)


@pytest.fixture
def retail_built(tmp_path):
    write_auxen(tmp_path)
    write_synthetic_retail(tmp_path / "retail")
    assert ingest_retail(1, tmp_path / "retail").status == "loaded"
    build()


def test_ntile_scores_split_like_sql():
    scores = rfm.ntile_scores(pd.Series(range(12)))
    assert scores.value_counts().sort_index().tolist() == [3, 3, 2, 2, 2]        # 12 = 5 groups of 3,3,2,2,2
    assert scores.tolist() == sorted(scores.tolist())
    assert rfm.ntile_scores(pd.Series(range(3))).tolist() == [1, 2, 3]            # fewer rows than groups


def test_segment_rules_first_match_wins():
    frame = pd.DataFrame({"r_score": [5, 1, 3], "f_score": [5, 1, 3], "m_score": [5, 1, 3]})
    rules = [{"name": "Top", "r_min": 4, "f_min": 4, "m_min": 4}, {"name": "Low", "r_max": 2}, {"name": "Rest"}]
    assert rfm.assign_segments(frame, rules).tolist() == ["Top", "Low", "Rest"]
    assert rfm.assign_segments(frame, [{"name": "Top", "r_min": 4}]).tolist() == ["Top", "Unclassified", "Unclassified"]


def test_rfm_pandas_matches_sql_on_every_customer(retail_built):
    result = rfm.compare()
    assert result["customers"] == 123 and result["problems"] == []
    assert rfm.main() == 0


def test_cohorts_pandas_match_sql(retail_built):
    result = cohort.compare()
    assert result["rows"] > 20 and result["problems"] == []
    first = cohort.compute_cohorts(load_lines()).query("month_index == 0")
    assert (first["retention_pct"] == 100.0).all()


def test_pareto_pandas_matches_sql_for_customers_and_products(retail_built):
    for by in ("customers", "products"):
        result = pareto.compare(by)
        assert result["problems"] == [], by
        assert set(result["classes"].index) <= {"A", "B", "C"}
    assert pareto.main() == 0

def test_cohort_rounds_half_up_like_sql():
    # 16 customers join in January; 1 of them buys again in February: 1/16 = 6.25%, which SQL rounds to 6.3
    rows = [{"customer_key": c, "invoice_no": f"A{c}", "is_return": False, "line_amount": 1.0,
             "month_start": pd.Timestamp(2010, 1, 1)} for c in range(1, 17)]
    rows.append({"customer_key": 1, "invoice_no": "B1", "is_return": False, "line_amount": 1.0,
                 "month_start": pd.Timestamp(2010, 2, 1)})
    table = cohort.compute_cohorts(pd.DataFrame(rows)).set_index("month_index")
    assert table.loc[1, "retention_pct"] == 6.3 and table.loc[0, "retention_pct"] == 100.0


def test_pareto_keeps_exact_ties_in_key_order():
    # key 2 sums 0.1 + 0.2 (float 0.30000000000000004), key 1 is 0.3: equal money, so the lower key goes first
    lines = pd.DataFrame({"customer_key": [2, 2, 1], "product_key": [1, 1, 2], "is_return": False,
                          "line_amount": [0.1, 0.2, 0.3]})
    assert pareto.compute_pareto(lines, "customers")["entity_key"].tolist() == [1, 2]

def test_a_tampered_sql_result_is_caught(retail_built):
    from sqlalchemy import text
    from auxen_growth.db import get_engine
    with get_engine().begin() as conn:
        conn.execute(text("UPDATE mart.retail_rfm SET f_score = CASE WHEN f_score = 5 THEN 1 ELSE 5 END WHERE customer_key = (SELECT MIN(customer_key) FROM mart.retail_rfm)"))
    assert any("f_score" in p for p in rfm.compare()["problems"])