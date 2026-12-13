"""Three-month revenue forecast for the retail data (blueprint 18.3), with an honest backtest.

Plain words: we hide the last few months, forecast them, and see how far off we were. Doing that again and again with a
growing history is a rolling-origin backtest. A model is only worth trusting if it beats two very simple guesses:
- seasonal naive: "next March will look like last March"
- mean: "every month will look like the average month"

What the data can and cannot support (this is why the model list looks the way it does):
- Gate: needs `forecast_min_months` complete months (24). The last month is dropped when the data stops part way through it.
  A partial FIRST month cannot be detected from the data (the SQL view only flags the last month); check the first month yourself.
- statsmodels cannot fit a seasonal ETS model on fewer than 24 months. Every backtest training window is shorter than 24
  months, so seasonal ETS CANNOT be backtested here. It is fitted for the final forecast only (when 24 or more months exist)
  and is labelled "not backtested". A non-seasonal damped-trend ETS and two SARIMA variants are backtested instead.
- With only about 2 years the folds overlap heavily (each fold shares most of its history with the next), so the backtest
  has little independent evidence. A simple baseline winning is a normal and honest outcome.
- Intervals are 80 percent ranges and are illustrative: they assume the future behaves like the past.
"""
from __future__ import annotations

import warnings
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy import stats
from statsmodels.tsa.holtwinters import ExponentialSmoothing
from statsmodels.tsa.statespace.sarimax import SARIMAX

from ..gates import GateResult, gate_check
from .retail_data import load_monthly_revenue

HORIZON = 3
SEASON = 12
MIN_TRAIN = 15                 # shortest training window used in the backtest
INTERVAL_LEVEL = 0.80
Z = float(stats.norm.ppf(0.5 + INTERVAL_LEVEL / 2))
BASELINES = ("seasonal_naive", "mean")
BACKTESTED_MODELS = ("seasonal_naive", "mean", "ets_damped", "sarima_diff", "sarima_ar1")
ALL_MODELS = BACKTESTED_MODELS + ("ets_seasonal",)
MODEL_LABELS = {
    "seasonal_naive": "Seasonal naive (same month last year)",
    "mean": "Mean of all months",
    "ets_damped": "ETS, damped trend (no seasonality)",
    "sarima_diff": "SARIMA(0,1,0)(0,1,0,12)",
    "sarima_ar1": "SARIMA(1,0,0)(0,1,0,12) with constant",
    "ets_seasonal": "ETS, additive seasonality (not backtested)",
}


class ForecastError(Exception):
    """A model could not be fitted. The backtest records this as a failure and carries on."""


def complete_months(monthly: pd.DataFrame) -> pd.Series:
    """Net revenue per COMPLETE month as a series with a monthly index. A last month flagged partial is dropped."""
    frame = monthly.sort_values("month")
    if len(frame) and bool(frame["is_partial_month"].iloc[-1]):
        frame = frame.iloc[:-1]
    series = pd.Series(frame["net_revenue"].to_numpy(dtype=float), index=pd.DatetimeIndex(frame["month"], freq=None))
    if len(series) > 2:
        series.index = pd.DatetimeIndex(series.index, freq="MS")
    return series


def forecast_gate(n_complete_months: int) -> GateResult:
    """Test T-16: forecasting needs forecast_min_months complete months."""
    return gate_check("forecast_min_months", n_complete_months)


def smape(actual, forecast) -> float:
    """Symmetric mean absolute percentage error, in percent (0 is perfect, 200 is worst). Pairs where both are 0 are skipped."""
    a, f = np.asarray(actual, dtype=float), np.asarray(forecast, dtype=float)
    denom = np.abs(a) + np.abs(f)
    keep = denom > 0
    return float(np.mean(200 * np.abs(a[keep] - f[keep]) / denom[keep])) if keep.any() else float("nan")


def mae(actual, forecast) -> float:
    return float(np.mean(np.abs(np.asarray(actual, dtype=float) - np.asarray(forecast, dtype=float))))


def _future_index(train: pd.Series, h: int) -> pd.DatetimeIndex:
    return pd.date_range(train.index[-1] + pd.offsets.MonthBegin(1), periods=h, freq="MS")


def forecast_with(model: str, train: pd.Series, h: int = HORIZON, intervals: bool = True, seed: int = 42) -> pd.DataFrame:
    """Forecast h months ahead. Returns month, point, low, high (low and high are NaN when intervals=False)."""
    y = train.to_numpy(dtype=float)
    n = len(y)
    low = high = None
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            if model == "seasonal_naive":
                if n < SEASON:
                    raise ForecastError(f"needs at least {SEASON} months, have {n}")
                point = np.array([y[n - SEASON + (i % SEASON)] for i in range(h)])
                if intervals and n >= SEASON + 2:
                    sd = float(np.std(y[SEASON:] - y[:-SEASON], ddof=1))
                    low, high = point - Z * sd, point + Z * sd
            elif model == "mean":
                point = np.full(h, y.mean())
                if intervals and n >= 2:
                    sd = float(y.std(ddof=1) * np.sqrt(1 + 1 / n))
                    low, high = point - Z * sd, point + Z * sd
            elif model in ("ets_damped", "ets_seasonal"):
                seasonal = model == "ets_seasonal"
                if seasonal and n < 2 * SEASON:
                    raise ForecastError(f"seasonal ETS needs at least {2 * SEASON} months, have {n}")
                fit = ExponentialSmoothing(
                    train, trend=None if seasonal else "add", damped_trend=not seasonal, seasonal="add" if seasonal else None,
                    seasonal_periods=SEASON if seasonal else None, initialization_method="estimated").fit()
                point = np.asarray(fit.forecast(h), dtype=float)
                if intervals:
                    sims = np.asarray(fit.simulate(h, repetitions=500, error="add", random_state=seed), dtype=float)
                    low = np.quantile(sims, 0.5 - INTERVAL_LEVEL / 2, axis=1)
                    high = np.quantile(sims, 0.5 + INTERVAL_LEVEL / 2, axis=1)
            elif model in ("sarima_diff", "sarima_ar1"):
                order, trend = ((0, 1, 0), None) if model == "sarima_diff" else ((1, 0, 0), "c")
                fit = SARIMAX(train, order=order, seasonal_order=(0, 1, 0, SEASON), trend=trend,
                              enforce_stationarity=False, enforce_invertibility=False).fit(disp=False)
                result = fit.get_forecast(h)
                point = np.asarray(result.predicted_mean, dtype=float)
                if intervals:
                    ci = np.asarray(result.conf_int(alpha=1 - INTERVAL_LEVEL), dtype=float)
                    low, high = ci[:, 0], ci[:, 1]
            else:
                raise ForecastError(f"unknown model '{model}'")
    except ForecastError:
        raise
    except Exception as exc:                                    # statsmodels raises many kinds of errors
        raise ForecastError(f"{model} could not be fitted: {str(exc)[:120]}") from None
    if not np.isfinite(point).all():
        raise ForecastError(f"{model} produced a forecast that is not a number")
    nan = np.full(h, np.nan)
    return pd.DataFrame({"month": _future_index(train, h), "point": point,
                         "low": nan if low is None else low, "high": nan if high is None else high})


def rolling_backtest(series: pd.Series, h: int = HORIZON, min_train: int = MIN_TRAIN, models=BACKTESTED_MODELS) -> pd.DataFrame:
    """One row per (fold, model, step): origin_month (the last training month), step (1 to h), month, actual, forecast.
    forecast is NaN when the model could not be fitted on that fold."""
    rows = []
    n = len(series)
    for end in range(min_train, n - h + 1):
        train, test = series.iloc[:end], series.iloc[end:end + h]
        for model in models:
            try:
                f = forecast_with(model, train, h, intervals=False)["point"].to_numpy()
            except ForecastError:
                f = np.full(h, np.nan)
            for step in range(h):
                rows.append({"fold": end - min_train + 1, "origin_month": train.index[-1], "model": model, "step": step + 1,
                             "month": test.index[step], "actual": float(test.iloc[step]), "forecast": float(f[step])})
    return pd.DataFrame(rows, columns=["fold", "origin_month", "model", "step", "month", "actual", "forecast"])


def backtest_metrics(backtest: pd.DataFrame) -> pd.DataFrame:
    """MAE and sMAPE per model. Scored only on the (fold, step) pairs where EVERY model produced a forecast, so models are
    compared on the same months. fit_failures counts the fold-steps where that model failed."""
    if backtest.empty:
        return pd.DataFrame(columns=["model", "mae", "smape", "scored_points", "folds", "fit_failures", "is_baseline"])
    wide = backtest.pivot_table(index=["fold", "step"], columns="model", values="forecast", dropna=False)
    actual = backtest.drop_duplicates(["fold", "step"]).set_index(["fold", "step"])["actual"]
    common = wide.dropna().index
    out = []
    for model in wide.columns:
        failures = int(wide[model].isna().sum())
        if len(common):
            a, f = actual.loc[common].to_numpy(), wide.loc[common, model].to_numpy()
            out.append({"model": model, "mae": mae(a, f), "smape": smape(a, f), "scored_points": len(common),
                        "folds": int(common.get_level_values("fold").nunique()), "fit_failures": failures,
                        "is_baseline": model in BASELINES})
        else:
            out.append({"model": model, "mae": np.nan, "smape": np.nan, "scored_points": 0, "folds": 0,
                        "fit_failures": failures, "is_baseline": model in BASELINES})
    return pd.DataFrame(out).sort_values("smape", na_position="last").reset_index(drop=True)


@dataclass
class ForecastResult:
    status: str                         # insufficient or ok
    message: str
    n_complete_months: int
    series: pd.Series | None = None
    backtest: pd.DataFrame | None = None
    metrics: pd.DataFrame | None = None
    forecast: pd.DataFrame | None = None        # model, month, point, low, high, backtested, recommended
    best_model: str | None = None
    baseline_best: bool = False
    notes: list = field(default_factory=list)


def run_forecast(monthly: pd.DataFrame | None = None, engine=None, h: int = HORIZON, min_train: int = MIN_TRAIN) -> ForecastResult:
    """Gate, backtest, then forecast the next h months with every model. 'insufficient data' when the gate fails."""
    monthly = load_monthly_revenue(engine) if monthly is None else monthly
    series = complete_months(monthly)
    gate = forecast_gate(len(series))
    if not gate.passed:
        return ForecastResult("insufficient", gate.message, len(series))
    notes = [f"{len(series)} complete months used"
             + (" (the last month is partial and was dropped)" if len(monthly) > len(series) else ""),
             "the backtest folds overlap heavily, so differences between models are weak evidence",
             "intervals are 80 percent ranges and illustrative"]
    backtest = rolling_backtest(series, h, min_train)
    metrics = backtest_metrics(backtest)
    scored = metrics[metrics["smape"].notna()]
    best = str(scored.iloc[0]["model"]) if len(scored) else None
    baseline_best = bool(best in BASELINES) if best else False
    if baseline_best:
        notes.append(f"a simple baseline ({MODEL_LABELS[best]}) had the lowest backtest error: no model beat it")
    elif best:
        runner_up = scored[scored["is_baseline"]].iloc[0]
        notes.append(f"{MODEL_LABELS[best]} beat the best baseline ({MODEL_LABELS[str(runner_up['model'])]}) on sMAPE "
                     f"({scored.iloc[0]['smape']:.1f} vs {runner_up['smape']:.1f})")
    frames, failed = [], []
    for model in ALL_MODELS:
        try:
            f = forecast_with(model, series, h)
        except ForecastError as exc:
            failed.append(str(exc))
            continue
        f.insert(0, "model", model)
        f["backtested"] = model in BACKTESTED_MODELS
        f["recommended"] = model == best
        frames.append(f)
    notes += [f"final forecast not produced: {msg}" for msg in failed]
    forecast = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(
        columns=["model", "month", "point", "low", "high", "backtested", "recommended"])
    return ForecastResult("ok", gate.message, len(series), series, backtest, metrics, forecast, best, baseline_best, notes)
