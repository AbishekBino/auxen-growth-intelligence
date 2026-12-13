"""Stage 13 tests: retail cross-checks T-12 (RFM), T-13 (cohorts), T-14 (Pareto), the retail half of T-16 and the forecast.
All data here is SYNTHETIC (tests/retail_synth.py), never UCI or Auxen data. Small cases are worked out by hand."""
from datetime import datetime

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import text

from auxen_growth.analytics import retail_checks
from auxen_growth.analytics import retail_cohort as cohort, retail_forecast as forecast, retail_pareto as pareto, retail_rfm as rfm
from auxen_growth.analytics.retail_data import RetailAnalyticsError, load_monthly_revenue, load_sales_lines
from auxen_growth.db import get_engine
from auxen_growth.ingest.retail import ingest_retail
from auxen_growth.transform import marts
from retail_synth import write_synthetic_retail


# ---------- one synthetic retail database for the tests that read the marts ----------

@pytest.fixture(scope="module")
def retail_db(tmp_path_factory):
    engine = get_engine()
    with engine.begin() as conn:
        assert conn.execute(text("SELECT current_database()")).scalar() == "auxen_growth_test"
        conn.execute(text("TRUNCATE raw.auxen_project_costs, raw.auxen_projects, raw.auxen_posts, raw.auxen_leads, "
                          "raw.retail_transactions, ops.file_load_log, ops.rejected_records, ops.record_change_log, "
                          "ops.pipeline_run, ops.dq_result RESTART IDENTITY CASCADE"))
        conn.execute(text("DROP TABLE IF EXISTS staging.stg_retail_lines"))
        conn.execute(text("DELETE FROM ops.cleaning_log"))
    folder = tmp_path_factory.mktemp("synthetic_retail")
    write_synthetic_retail(folder / "retail_synthetic.csv")
    assert ingest_retail(1, folder).status == "loaded"
    assert marts.build_marts(1).status == "success"
    return engine


@pytest.fixture(scope="module")
def lines(retail_db):
    return load_sales_lines(retail_db)


# ---------- NTILE rule (pure, plus a check against PostgreSQL itself) ----------

def test_ntile_positions_hand_cases():
    assert list(rfm.ntile_positions(10)) == [1, 1, 2, 2, 3, 3, 4, 4, 5, 5]
    assert list(rfm.ntile_positions(7)) == [1, 1, 2, 2, 3, 4, 5]            # the extra customers go to the FIRST groups
    assert list(rfm.ntile_positions(3)) == [1, 2, 3]
    assert list(rfm.ntile_positions(0)) == []


def test_ntile_positions_equal_postgres_ntile_for_every_size(retail_db):
    with retail_db.connect() as conn:
        for n in range(1, 81):
            sql = [r[0] for r in conn.execute(text(f"SELECT NTILE(5) OVER (ORDER BY g) FROM generate_series(1,{n}) g ORDER BY g"))]
            assert list(rfm.ntile_positions(n)) == sql, f"differs from SQL NTILE at n={n}"


def test_blueprint_qcut_suggestion_is_not_the_same_as_ntile():
    """The blueprint named pd.qcut(rank) as the cross-check. It disagrees with SQL NTILE when n is not a multiple of 5
    (and not 1 more than one), so using it would make T-12 fail. This test records that finding."""
    n = 17
    df = pd.DataFrame({"customer_key": range(1, n + 1), "v": range(1, n + 1)})
    assert list(rfm.ntile_scores(df, "v", True)) != list(rfm.qcut_scores(df, "v", True))
    assert list(rfm.qcut_scores(df, "v", True)) == [1, 1, 1, 1, 2, 2, 2, 3, 3, 3, 4, 4, 4, 5, 5, 5, 5]
    df20 = pd.DataFrame({"customer_key": range(1, 21), "v": range(1, 21)})
    assert list(rfm.ntile_scores(df20, "v", True)) == list(rfm.qcut_scores(df20, "v", True))   # they agree when n divides by 5


# ---------- RFM by hand ----------

def line(customer, invoice, day, amount_e4, is_return=False, product=1):
    return {"customer_key": customer, "product_key": product, "invoice_no": invoice, "order_date": pd.Timestamp(day),
            "is_return": is_return, "amount_e4": amount_e4}


def frame(rows):
    out = pd.DataFrame(rows)
    out["customer_key"] = out["customer_key"].astype("Int64")
    return out


def test_rfm_hand_calculation_with_ties_returns_and_guests():
    lines_ = frame([
        line(1, "A1", "2011-01-01", 100_0000), line(1, "A2", "2011-01-10", 50_0000),               # 2 orders, 150
        line(2, "B1", "2011-01-05", 30_0000),                                                      # 1 order
        line(3, "C1", "2011-01-20", 30_0000),                                                      # ties with customer 2 on money
        line(4, "D1", "2011-01-02", 10_0000), line(4, "CD1", "2011-01-30", -5_0000, is_return=True),   # a later return counts for recency
        line(5, "E1", "2011-01-08", 80_0000, product=2),
        line(None, "G1", "2011-02-01", 999_0000),                                                  # guest: never in RFM, but sets the snapshot date
        line(6, "CF1", "2011-01-15", -9_0000, is_return=True),                                     # only a return: not in RFM at all
    ])
    table = rfm.compute_rfm(lines_).set_index("customer_key")
    assert sorted(table.index) == [1, 2, 3, 4, 5]
    snapshot = pd.Timestamp("2011-02-02")                                                          # day after the last line (the guest's)
    assert table.loc[1, "recency_days"] == (snapshot - pd.Timestamp("2011-01-10")).days == 23
    assert table.loc[4, "recency_days"] == (snapshot - pd.Timestamp("2011-01-30")).days == 3       # the return at 30 Jan counts
    assert (table.loc[1, "frequency"], table.loc[1, "monetary_e4"]) == (2, 150_0000)
    assert (table.loc[4, "frequency"], table.loc[4, "monetary_e4"]) == (1, 10_0000)                # returns are not in monetary
    # five customers means one customer per score. Recency: longest ago = score 1.
    by_recency = table.sort_values(["recency_days", table.index.name], ascending=[False, True]).index.tolist()
    assert [int(table.loc[c, "r_score"]) for c in by_recency] == [1, 2, 3, 4, 5]
    # money ties (customers 2 and 3 both 30): the smaller customer_key gets the lower score
    assert table.loc[2, "m_score"] < table.loc[3, "m_score"]
    assert table.loc[1, "m_score"] == 5 and table.loc[5, "m_score"] == 4 and table.loc[4, "m_score"] == 1   # money: 150, 80, ..., 10
    assert table.loc[1, "f_score"] == 5                                                            # the only 2-order customer is on top


def test_segment_rules_first_match_wins_and_unclassified_fallback():
    rules = rfm.load_segment_rules()
    df = pd.DataFrame({"r_score": [5, 3, 5, 1, 1, 3], "f_score": [5, 3, 1, 4, 1, 2], "m_score": [5, 1, 5, 1, 1, 3]})
    assert list(rfm.assign_segments(df, rules)) == ["Champions", "Loyal", "New", "At Risk", "Lost", "Needs Attention"]
    assert list(rfm.assign_segments(df.head(1), [{"name": "Only high", "r_min": 6}])) == ["Unclassified"]


def test_rfm_gate_small_n_fails_and_retail_size_passes():
    gate = rfm.rfm_gate(28)
    assert gate.passed is False and "insufficient data" in gate.message and "100" in gate.message       # T-16, Auxen-sized
    assert rfm.rfm_gate(5942).passed is True                                                             # the real retail customer count


# ---------- T-12, T-13, T-14 on the loaded synthetic retail data ----------

def test_t12_sql_rfm_equals_pandas_rfm_customer_by_customer(retail_db, lines):
    comparison = rfm.compare_with_sql(retail_db, lines)
    assert comparison.passed, (comparison.field_mismatches, comparison.only_in_sql, comparison.only_in_pandas)
    assert comparison.customers_sql == comparison.customers_pandas > 300
    assert comparison.identical_segment_counts and len(comparison.segment_counts) >= 5
    assert all(v == 0 for v in comparison.field_mismatches.values()) and set(comparison.field_mismatches) >= {"r_score", "segment", "monetary_e4"}


def test_t12_data_exercises_the_ntile_remainder_and_heavy_ties(lines):
    table = rfm.customer_table(lines)
    assert len(table) % 5 in (2, 3, 4), "pick a synthetic customer count where qcut and NTILE differ"
    assert (table["frequency"] == 1).sum() >= 20 and table["frequency"].nunique() < len(table) / 5   # heavy ties in frequency
    assert table["monetary_e4"].nunique() > 0.9 * len(table)
    drift = rfm.qcut_disagreement(rfm.compute_rfm(lines))
    assert drift["customers"] == len(table) and sum(drift[c] for c in rfm.SCORE_COLUMNS) > 0     # qcut WOULD have broken T-12


def test_t12_detects_a_tampered_sql_score(retail_db, lines):
    with retail_db.begin() as conn:
        original = conn.execute(text("SELECT customer_key, r_score FROM mart.retail_rfm ORDER BY customer_key LIMIT 1")).one()
        conn.execute(text("UPDATE mart.retail_rfm SET r_score = CASE WHEN r_score = 1 THEN 2 ELSE 1 END WHERE customer_key = :k"),
                     {"k": original.customer_key})
    try:
        comparison = rfm.compare_with_sql(retail_db, lines)
        assert comparison.passed is False and comparison.field_mismatches["r_score"] == 1
    finally:
        with retail_db.begin() as conn:
            conn.execute(text("UPDATE mart.retail_rfm SET r_score = :s WHERE customer_key = :k"),
                         {"s": original.r_score, "k": original.customer_key})
    assert rfm.compare_with_sql(retail_db, lines).passed


def test_segment_summary_matches_the_sql_segment_view(retail_db, lines):
    mine = rfm.segment_summary(rfm.compute_rfm(lines)).set_index("segment")
    with retail_db.connect() as conn:
        theirs = pd.read_sql(text("SELECT * FROM mart.v_retail_rfm_segments"), conn).set_index("segment")
    assert set(mine.index) == set(theirs.index)
    for seg in mine.index:
        assert mine.loc[seg, "customers"] == theirs.loc[seg, "customers"]
        assert mine.loc[seg, "revenue"] == pytest.approx(float(theirs.loc[seg, "revenue"]), abs=0.006)
        assert mine.loc[seg, "avg_recency_days"] == pytest.approx(float(theirs.loc[seg, "avg_recency_days"]), abs=0.06)


def test_cohort_hand_calculation():
    lines_ = frame([
        line(1, "A", "2011-01-10", 10), line(1, "B", "2011-01-25", 10), line(1, "C", "2011-03-02", 10),     # joins Jan, back in Mar
        line(2, "D", "2011-01-31", 10),                                                                      # joins Jan, never back
        line(3, "E", "2011-02-14", 10), line(3, "F", "2011-03-01", 10),                                      # joins Feb, back in Mar
        line(4, "G", "2011-03-05", 10),                                                                      # joins Mar
        line(1, "CR", "2011-02-20", -10, is_return=True),                                                    # a return is not an order
        line(None, "H", "2011-01-12", 10),                                                                   # guest, ignored
    ])
    got = cohort.cohort_retention(lines_).set_index(["cohort_month", "month_index"])
    jan, feb, mar = (pd.Timestamp(f"2011-0{m}-01") for m in (1, 2, 3))
    assert got.loc[(jan, 0), ["cohort_size", "active_customers", "retention_pct"]].tolist() == [2, 2, 100.0]
    assert got.loc[(jan, 1), "active_customers"] if (jan, 1) in got.index else True
    assert (jan, 1) not in got.index                                                   # nobody from the January cohort ordered in February
    assert got.loc[(jan, 2), ["active_customers", "retention_pct"]].tolist() == [1, 50.0]
    assert got.loc[(feb, 1), ["cohort_size", "active_customers", "retention_pct"]].tolist() == [1, 1, 100.0]
    assert got.loc[(mar, 0), "retention_pct"] == 100.0 and (mar, 1) not in got.index   # not observed yet: absent, not zero
    matrix = cohort.retention_matrix(cohort.cohort_retention(lines_))
    assert matrix.loc[jan, 2] == 50.0 and np.isnan(matrix.loc[feb, 2])


def test_cohort_rounds_half_up_like_sql():
    # 1 of 8 = 12.5 percent exactly; 1 of 16 = 6.25 percent, which SQL ROUND turns into 6.3 (half away from zero)
    rows = [line(c, f"I{c}", "2011-01-01", 10) for c in range(1, 17)] + [line(1, "J", "2011-02-01", 10)]
    got = cohort.cohort_retention(frame(rows)).set_index("month_index")
    assert got.loc[1, "retention_pct"] == 6.3


def test_t13_sql_cohorts_equal_pandas_cohorts_every_cell(retail_db, lines):
    comparison = cohort.compare_with_sql(retail_db, lines)
    assert comparison.passed, comparison
    assert comparison.cells_sql > 200 and comparison.sampled_cohort_cells > 20 and comparison.sampled_cohort_differing == 0
    assert cohort.compare_with_sql(retail_db, lines, sample_cohort="2010-03").sampled_cohort == "2010-03"


def test_t13_detects_a_missing_order(retail_db, lines):
    damaged = lines[~((lines["customer_key"] == lines.loc[lines["customer_key"].notna(), "customer_key"].iloc[0]) & ~lines["is_return"])]
    assert cohort.compare_with_sql(retail_db, damaged).passed is False


def test_pareto_hand_calculation_and_exact_class_boundary():
    # revenue 80 / 15 / 5: customer 1 sits EXACTLY on 80 percent, which is class A (<= 0.80); customer 2 reaches 95 exactly, class B
    lines_ = frame([line(1, "A", "2011-01-01", 80_0000), line(2, "B", "2011-01-02", 15_0000), line(3, "C", "2011-01-03", 5_0000),
                    line(2, "R", "2011-01-04", -3_0000, is_return=True), line(None, "G", "2011-01-05", 500_0000)])
    table = pareto.pareto_table(lines_, "customers")
    assert table["entity_key"].tolist() == [1, 2, 3] and table["revenue_e4"].tolist() == [80_0000, 15_0000, 5_0000]
    assert table["abc_class"].tolist() == ["A", "B", "C"]
    assert table["cum_share"].tolist() == pytest.approx([0.80, 0.95, 1.0])
    assert table["entity_pct"].tolist() == pytest.approx([1 / 3, 2 / 3, 1.0])
    assert pareto.share_at_entity_pct(table, 0.20) == 0.0                    # no entity is inside the first 20 percent of 3
    assert pareto.share_at_entity_pct(table, 0.34) == pytest.approx(0.80)


def test_pareto_tie_break_is_smaller_key_first():
    lines_ = frame([line(7, "A", "2011-01-01", 10_0000), line(3, "B", "2011-01-01", 10_0000), line(5, "C", "2011-01-01", 10_0000)])
    assert pareto.pareto_table(lines_)["entity_key"].tolist() == [3, 5, 7]


def test_t14_sql_pareto_equals_pandas_pareto_for_customers_and_products(retail_db, lines):
    for entity in ("customers", "products"):
        comparison = pareto.compare_with_sql(entity, retail_db, lines)
        assert comparison.passed, comparison
        assert comparison.order_identical and comparison.max_share_gap <= pareto.SHARE_TOLERANCE
        assert 0.2 < comparison.share_at_20_pandas < 1.0 and comparison.share_at_20_sql == pytest.approx(comparison.share_at_20_pandas)


def test_t14_detects_a_changed_amount(retail_db, lines):
    damaged = lines.copy()
    idx = damaged.index[(~damaged["is_return"]) & damaged["customer_key"].notna()][0]
    damaged.loc[idx, "amount_e4"] += 10_000
    assert pareto.compare_with_sql("customers", retail_db, damaged).passed is False


def test_retail_checks_runner_passes_and_prints_each_check(retail_db, lines, capsys):
    results = retail_checks.run_checks(retail_db)
    assert [r[0] for r in results][:2] == ["T-12 SQL RFM vs pandas RFM", "T-13 SQL cohort retention vs pandas"]
    assert all(passed for _, passed, _ in results), results
    assert retail_checks.main([]) == 0
    out = capsys.readouterr().out
    assert out.count("PASS") == 6 and "FAIL" not in out and "T-14 SQL Pareto vs pandas (products)" in out


def test_retail_checks_runner_explains_missing_marts(monkeypatch, capsys):
    def boom(*a, **k):
        raise RetailAnalyticsError("mart.fact_sales_line does not exist. Load the retail file first.")
    monkeypatch.setattr(retail_checks, "load_sales_lines", boom)
    assert retail_checks.main([]) == 2 and "Cannot run" in capsys.readouterr().out


# ---------- forecast ----------

def monthly(values, start="2009-12-01", partial_last=False):
    months = pd.date_range(start, periods=len(values), freq="MS")
    flags = [False] * (len(values) - 1) + [partial_last]
    return pd.DataFrame({"month": months, "net_revenue": values, "is_partial_month": flags})


SEASONAL_24 = list((100 + 10 * np.arange(24)) * np.tile([1.0, 0.9, 0.95, 1.0, 1.05, 1.0, 0.95, 1.0, 1.1, 1.3, 1.6, 1.9], 2))


def test_complete_months_drops_a_partial_last_month():
    s = forecast.complete_months(monthly(SEASONAL_24 + [5.0], partial_last=True))
    assert len(s) == 24 and s.index[-1] == pd.Timestamp("2011-11-01")
    assert len(forecast.complete_months(monthly(SEASONAL_24))) == 24


def test_forecast_gate_says_insufficient_data_below_24_months():
    result = forecast.run_forecast(monthly(SEASONAL_24[:23]))
    assert result.status == "insufficient" and "insufficient data" in result.message and "24" in result.message
    assert result.forecast is None and result.metrics is None
    partial = forecast.run_forecast(monthly(SEASONAL_24 + [1.0], partial_last=True))          # 24 complete + 1 partial: passes
    assert partial.status == "ok" and partial.n_complete_months == 24
    assert forecast.run_forecast(monthly(SEASONAL_24[:23] + [1.0], partial_last=True)).status == "insufficient"   # 22 complete


def test_baselines_by_hand():
    y = pd.Series(np.arange(1.0, 25.0), index=pd.date_range("2009-12-01", periods=24, freq="MS"))
    sn = forecast.forecast_with("seasonal_naive", y, 3, intervals=False)
    assert sn["point"].tolist() == [13.0, 14.0, 15.0]                                           # same months one year earlier
    assert sn["month"].tolist() == list(pd.date_range("2011-12-01", periods=3, freq="MS"))
    assert forecast.forecast_with("mean", y, 3, intervals=False)["point"].tolist() == [12.5] * 3
    exact = forecast.forecast_with("seasonal_naive", y, 3)                                        # every year is exactly 12 higher: no spread
    assert (exact["low"] == exact["point"]).all() and (exact["high"] == exact["point"]).all()
    noisy = y + np.array([0, 2, -1, 3, 1, -2, 4, 0, -3, 2, 1, -1, 1, 3, -2, 0, 2, -1, 0, 4, -2, 1, 3, -3], dtype=float)
    with_ci = forecast.forecast_with("seasonal_naive", noisy, 3)
    assert (with_ci["low"] < with_ci["point"]).all() and (with_ci["high"] > with_ci["point"]).all()
    with pytest.raises(forecast.ForecastError):
        forecast.forecast_with("seasonal_naive", y.iloc[:10], 3)
    with pytest.raises(forecast.ForecastError):
        forecast.forecast_with("not_a_model", y)


def test_error_measures_by_hand():
    assert forecast.mae([10, 20], [12, 17]) == 2.5
    assert forecast.smape([100, 200], [110, 180]) == pytest.approx(np.mean([200 * 10 / 210, 200 * 20 / 380]))
    assert forecast.smape([0, 100], [0, 100]) == 0.0 and np.isnan(forecast.smape([0], [0]))


def test_backtest_shape_and_perfectly_seasonal_series():
    y = pd.Series(list(np.tile(np.arange(1.0, 13.0), 2)), index=pd.date_range("2009-12-01", periods=24, freq="MS"))
    bt = forecast.rolling_backtest(y)
    assert bt["fold"].nunique() == 7 and set(bt["model"]) == set(forecast.BACKTESTED_MODELS) and len(bt) == 7 * 3 * 5
    sn = bt[bt["model"] == "seasonal_naive"]
    assert (sn["forecast"] == sn["actual"]).all()                                               # a repeating pattern: naive is exact
    assert (bt.groupby("fold")["origin_month"].nunique() == 1).all() and (bt["month"] > bt["origin_month"]).all()
    metrics = forecast.backtest_metrics(bt).set_index("model")
    assert metrics.loc["seasonal_naive", "mae"] == 0.0 and metrics.loc["seasonal_naive", "smape"] == 0.0
    assert (metrics["scored_points"] == metrics["scored_points"].iloc[0]).all()                 # every model scored on the same months


def test_a_baseline_winning_is_reported_honestly():
    y = list(np.tile(np.arange(100.0, 112.0), 2))
    result = forecast.run_forecast(monthly(y))
    assert result.status == "ok" and result.best_model == "seasonal_naive" and result.baseline_best is True
    assert any("no model beat it" in n for n in result.notes)
    assert result.forecast["recommended"].sum() == 3 and set(result.forecast.loc[result.forecast["recommended"], "model"]) == {"seasonal_naive"}


def test_seasonal_ets_is_never_backtested_and_labelled_so():
    result = forecast.run_forecast(monthly(SEASONAL_24))
    assert "ets_seasonal" not in set(result.backtest["model"]) and "ets_seasonal" not in set(result.metrics["model"])
    ets = result.forecast[result.forecast["model"] == "ets_seasonal"]
    assert len(ets) == 3 and ets["backtested"].eq(False).all() and ets["recommended"].eq(False).all()
    assert set(result.forecast["model"]) == set(forecast.ALL_MODELS)
    assert (result.forecast["low"] <= result.forecast["high"]).all()
    assert "ets_seasonal" not in forecast.BACKTESTED_MODELS and "not backtested" in forecast.MODEL_LABELS["ets_seasonal"]


def test_forecast_on_the_synthetic_retail_database(retail_db):
    result = forecast.run_forecast(load_monthly_revenue(retail_db))
    assert result.status == "ok" and result.n_complete_months == 24 and any("partial and was dropped" in n for n in result.notes)
    assert result.metrics["fit_failures"].sum() == 0 and result.metrics["folds"].eq(7).all()
    assert result.forecast["month"].min() == pd.Timestamp("2011-12-01") and result.forecast["month"].max() == pd.Timestamp("2012-02-01")
    assert result.best_model in forecast.BACKTESTED_MODELS
    assert forecast.forecast_gate(24).passed
