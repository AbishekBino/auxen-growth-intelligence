"""Stage 12 tests: forecast metrics, backtest and gate. Data here is SYNTHETIC.

Business question: does the forecast code score models correctly and refuse to run on too little history?
Why it matters:    a forecast with wrong scoring, or one run on 8 months of data, would mislead.
How to read it:    all tests should pass.
"""
import numpy as np
import pandas as pd

from auxen_growth.analytics import forecast
from auxen_growth.gates import gate_check


def synthetic(months=24, seed=1):
    rng = np.random.default_rng(seed)
    pattern = 100 + 30 * np.sin(np.arange(months) / 12 * 2 * np.pi)
    return pd.Series(pattern + rng.normal(0, 3, months),
                     index=pd.date_range("2020-01-01", periods=months, freq="MS"))


def test_metrics_known_values():
    assert forecast.mae([10, 20], [12, 17]) == 2.5
    assert round(forecast.smape([100, 100], [110, 90]), 4) == round(100 * np.mean([10 / 105, 10 / 95]), 4)
    assert forecast.smape([0], [0]) == 0.0


def test_seasonal_naive_repeats_last_year():
    s = synthetic(24)
    assert np.allclose(forecast.seasonal_naive(s, 3), s.iloc[12:15].to_numpy())


def test_backtest_uses_only_the_past():
    s = synthetic(24)
    bt = forecast.backtest(s)
    assert not bt.empty
    assert (bt["month"] > bt["origin"]).all()                      # every prediction is for a later month
    row = bt[(bt["model"] == "mean") & (bt["step"] == 1)].iloc[0]
    train = s[s.index <= row["origin"]]
    assert abs(row["predicted"] - train.mean()) < 1e-9             # mean model saw only data up to the origin


def test_seasonal_naive_wins_on_a_pure_seasonal_series():
    s = pd.Series(np.tile([100, 120, 90, 110, 130, 95, 105, 125, 85, 115, 135, 100], 2).astype(float),
                  index=pd.date_range("2020-01-01", periods=24, freq="MS"))
    scores = forecast.score(forecast.backtest(s))
    assert scores.iloc[0]["model"] == "seasonal naive"
    assert scores.iloc[0]["MAE"] < 1e-9


def test_final_forecast_shape_and_label():
    out = forecast.final_forecast(synthetic(24))
    assert len(out) == 3 and (out["label"] == "illustrative").all()
    assert (out["low_95"] <= out["forecast"]).all() and (out["forecast"] <= out["high_95"]).all()


def test_gate_blocks_short_history():
    assert not gate_check("forecast_min_months", 12).passed
    assert gate_check("forecast_min_months", 24).passed