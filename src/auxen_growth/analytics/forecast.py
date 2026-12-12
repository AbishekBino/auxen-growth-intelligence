"""Retail revenue forecast with a rolling-origin backtest (blueprint 18.3). Retail data only.

Business question: can we forecast the next 3 months of retail net revenue, and is a model better than a simple rule?
Why it matters:    a forecast is only useful if it beats the simplest rule it could be replaced by.
How to read it:    lower MAE and lower sMAPE are better. If "seasonal naive" (same month last year) wins, that is the honest result.
Gate:              needs forecast_min_months complete months (config/gates.yaml); otherwise it prints "insufficient data".
"""
import warnings

import numpy as np
import pandas as pd
from sqlalchemy import text

from auxen_growth.db import get_engine
from auxen_growth.gates import gate_check

HORIZON = 3
SEASON = 12
MIN_TRAIN = 12            # smallest history a backtest origin may use (seasonal naive needs one full year)


def load_monthly() -> pd.Series:
    """Monthly net revenue from the warehouse view, WITHOUT the partial last month."""
    with get_engine().connect() as conn:
        frame = pd.read_sql(text("SELECT month, net_revenue::float AS net_revenue, is_partial_month "
                                 "FROM mart.v_retail_monthly_revenue ORDER BY month"), conn)
    frame["month"] = pd.to_datetime(frame["month"])
    frame = frame[~frame["is_partial_month"]]
    return pd.Series(frame["net_revenue"].to_numpy(), index=pd.DatetimeIndex(frame["month"], freq="MS"), name="net_revenue")


def mae(actual, predicted) -> float:
    return float(np.mean(np.abs(np.asarray(actual, float) - np.asarray(predicted, float))))


def smape(actual, predicted) -> float:
    a, p = np.asarray(actual, float), np.asarray(predicted, float)
    denom = (np.abs(a) + np.abs(p)) / 2
    return float(100 * np.mean(np.where(denom == 0, 0.0, np.abs(a - p) / np.where(denom == 0, 1, denom))))


# ---- the models: each takes a training Series and a horizon and returns an array of predictions ----
def seasonal_naive(train: pd.Series, h: int = HORIZON) -> np.ndarray:
    """Same month last year."""
    values = train.to_numpy(float)
    if len(values) < SEASON:
        raise ValueError("seasonal naive needs 12 months")
    return np.array([values[len(values) - SEASON + (i % SEASON)] for i in range(h)])


def mean_model(train: pd.Series, h: int = HORIZON) -> np.ndarray:
    return np.repeat(float(train.mean()), h)


def ets_model(train: pd.Series, h: int = HORIZON) -> np.ndarray:
    """Exponential smoothing with a damped trend and no seasonality (too little history for a seasonal fit in a backtest)."""
    from statsmodels.tsa.holtwinters import ExponentialSmoothing
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        fit = ExponentialSmoothing(train.to_numpy(float), trend="add", damped_trend=True).fit()
    return np.asarray(fit.forecast(h), float)


def ets_seasonal_model(train: pd.Series, h: int = HORIZON) -> np.ndarray:
    """Exponential smoothing with additive seasonality. Needs 24 months or more."""
    from statsmodels.tsa.holtwinters import ExponentialSmoothing
    if len(train) < 2 * SEASON:
        raise ValueError("seasonal ETS needs 24 months")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        fit = ExponentialSmoothing(train.to_numpy(float), trend=None, seasonal="add", seasonal_periods=SEASON).fit()
    return np.asarray(fit.forecast(h), float)


def sarima_model(train: pd.Series, h: int = HORIZON) -> np.ndarray:
    """SARIMA(1,0,0)(0,1,0,12): last year's pattern plus a one-step memory. Needs more than 12 months."""
    from statsmodels.tsa.statespace.sarimax import SARIMAX
    if len(train) <= SEASON + 3:
        raise ValueError("SARIMA needs more than 15 months")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        fit = SARIMAX(train.to_numpy(float), order=(1, 0, 0), seasonal_order=(0, 1, 0, SEASON),
                      enforce_stationarity=False, enforce_invertibility=False).fit(disp=False)
    return np.asarray(fit.forecast(h), float)


MODELS = {"seasonal naive": seasonal_naive, "mean": mean_model, "ETS (damped trend)": ets_model,
          "ETS (seasonal)": ets_seasonal_model, "SARIMA": sarima_model}


def backtest(series: pd.Series, h: int = HORIZON, min_train: int = MIN_TRAIN) -> pd.DataFrame:
    """Rolling origin: train on the first k months, predict the next h, move k forward by one month.
    Returns one row per (origin, model, step). A model that cannot be fitted at an origin is skipped, not faked."""
    rows = []
    for k in range(min_train, len(series) - h + 1):
        train, test = series.iloc[:k], series.iloc[k:k + h]
        for name, model in MODELS.items():
            try:
                predicted = model(train, h)
            except Exception:
                continue
            if not np.all(np.isfinite(predicted)):
                continue
            for step in range(h):
                rows.append({"origin": series.index[k - 1], "model": name, "step": step + 1,
                             "month": test.index[step], "actual": float(test.iloc[step]), "predicted": float(predicted[step])})
    return pd.DataFrame(rows, columns=["origin", "model", "step", "month", "actual", "predicted"])


def score(bt: pd.DataFrame) -> pd.DataFrame:
    """MAE and sMAPE per model, over the origins where that model could be fitted. n_origins says how many."""
    if bt.empty:
        return pd.DataFrame(columns=["model", "n_origins", "MAE", "sMAPE_pct"])
    rows = [{"model": m, "n_origins": int(g["origin"].nunique()), "MAE": mae(g["actual"], g["predicted"]),
             "sMAPE_pct": smape(g["actual"], g["predicted"])} for m, g in bt.groupby("model")]
    return pd.DataFrame(rows).sort_values("MAE").reset_index(drop=True)


def score_common(bt: pd.DataFrame) -> pd.DataFrame:
    """Same as score(), but only on origins where EVERY model could be fitted, so the comparison is fair."""
    if bt.empty:
        return score(bt)
    n_models = bt["model"].nunique()
    per_origin = bt.groupby("origin")["model"].nunique()
    return score(bt[bt["origin"].isin(per_origin[per_origin == n_models].index)])


def final_forecast(series: pd.Series, h: int = HORIZON) -> pd.DataFrame:
    """3-month forecast from the full history with approximate 95% intervals from SARIMA. Illustrative only."""
    from statsmodels.tsa.statespace.sarimax import SARIMAX
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        fit = SARIMAX(series.to_numpy(float), order=(1, 0, 0), seasonal_order=(0, 1, 0, SEASON),
                      enforce_stationarity=False, enforce_invertibility=False).fit(disp=False)
        pred = fit.get_forecast(h)
    interval = np.asarray(pred.conf_int(alpha=0.05))
    months = pd.date_range(series.index[-1] + pd.offsets.MonthBegin(1), periods=h, freq="MS")
    out = pd.DataFrame({"month": months, "forecast": np.asarray(pred.predicted_mean),
                        "low_95": interval[:, 0], "high_95": interval[:, 1]})
    out["seasonal_naive"] = seasonal_naive(series, h)
    out["label"] = "illustrative"
    return out


def run() -> dict:
    series = load_monthly()
    gate = gate_check("forecast_min_months", len(series))
    if not gate.passed:
        return {"gate": gate, "months": len(series)}
    bt = backtest(series)
    return {"gate": gate, "months": len(series), "series": series, "backtest": bt,
            "scores": score(bt), "scores_common": score_common(bt), "forecast": final_forecast(series)}


def main() -> None:
    result = run()
    print(result["gate"].message)
    if "scores" in result:
        print(result["scores"].round(1).to_string(index=False))


if __name__ == "__main__":
    main()