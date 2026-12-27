"""Writes the two small CSV files the Retail Power BI report reads for its forecast page (Stage 16b).

    python -m auxen_growth.report.powerbi_forecast

The forecast itself is made by analytics/retail_forecast.py (the same code as notebooks/retail/06_forecast): gate first, then a
rolling backtest, then the next 3 months. Power BI does NOT forecast anything. It only draws these files:
- forecast_chart.csv: one row per month: the actual revenue for history, the forecast (with an 80 percent range) for the next 3 months,
  and the seasonal-naive baseline beside it.
- backtest_metrics.csv: the backtest error of every model, so the page can show how far off the forecast has been.

If the gate fails (fewer than forecast_min_months complete months) nothing is written and the page must say "insufficient data".
The files hold monthly totals only (public retail data, no customers), so they are safe to commit.
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

import pandas as pd

from ..analytics import retail_forecast as rf
from ..config import ROOT

log = logging.getLogger("auxen_growth")

OUT_DIR = ROOT / "dashboard" / "powerbi_retail" / "data"
CHART_FILE = "forecast_chart.csv"
METRICS_FILE = "backtest_metrics.csv"
CHART_COLUMNS = ["month", "row_type", "actual", "forecast", "low", "high", "baseline_forecast", "model"]
METRIC_COLUMNS = ["model", "model_label", "mae", "smape", "scored_points", "folds", "fit_failures", "is_baseline", "recommended"]


def build_tables(result: rf.ForecastResult) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(chart rows, metric rows) from a ForecastResult with status 'ok'."""
    if result.status != "ok" or result.series is None or result.forecast is None or result.metrics is None:
        raise ValueError("there is no forecast to export (the gate failed)")
    best = result.best_model
    history = pd.DataFrame({"month": result.series.index, "row_type": "actual", "actual": result.series.to_numpy(),
                            "forecast": None, "low": None, "high": None, "baseline_forecast": None, "model": None})
    future = result.forecast[result.forecast["model"] == best].sort_values("month")
    baseline = result.forecast[result.forecast["model"] == "seasonal_naive"].set_index("month")["point"]
    rows = pd.DataFrame({"month": future["month"].to_numpy(), "row_type": "forecast", "actual": None,
                         "forecast": future["point"].to_numpy(), "low": future["low"].to_numpy(), "high": future["high"].to_numpy(),
                         "baseline_forecast": [baseline.get(m) for m in future["month"]],
                         "model": rf.MODEL_LABELS.get(best, best) if best else None})
    chart = pd.concat([history, rows], ignore_index=True)
    chart["month"] = pd.to_datetime(chart["month"]).dt.strftime("%Y-%m-%d")
    for col in ("actual", "forecast", "low", "high", "baseline_forecast"):
        chart[col] = pd.to_numeric(chart[col]).round(2)
    metrics = result.metrics.copy()
    metrics.insert(1, "model_label", metrics["model"].map(lambda m: rf.MODEL_LABELS.get(m, m)))
    metrics["recommended"] = metrics["model"] == best
    for col in ("mae", "smape"):
        metrics[col] = metrics[col].round(2)
    return chart[CHART_COLUMNS], metrics[METRIC_COLUMNS]


def write_files(result: rf.ForecastResult, out_dir: Path = OUT_DIR) -> list[Path]:
    chart, metrics = build_tables(result)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = [out_dir / CHART_FILE, out_dir / METRICS_FILE]
    chart.to_csv(paths[0], index=False, lineterminator="\n")
    metrics.to_csv(paths[1], index=False, lineterminator="\n")
    return paths


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    result = rf.run_forecast()
    if result.status != "ok":
        print(f"INSUFFICIENT DATA: {result.message}\nNothing was written. The forecast page must say 'insufficient data'.")
        return 1
    paths = write_files(result)
    print(f"{result.n_complete_months} complete months used. {result.message}")
    for note in result.notes:
        print("  -", note)
    best = result.metrics[result.metrics["model"] == result.best_model].iloc[0]
    print(f"model shown: {rf.MODEL_LABELS.get(result.best_model, result.best_model)}  "
          f"(backtest sMAPE {best['smape']:.1f}%, MAE {best['mae']:,.0f}; {int(best['scored_points'])} scored points)")
    fut = result.forecast[result.forecast["model"] == result.best_model]
    for _, r in fut.iterrows():
        print(f"  {pd.Timestamp(r['month']):%Y-%m}  forecast {r['point']:,.0f}  (80% range {r['low']:,.0f} to {r['high']:,.0f})")
    for p in paths:
        print("written:", p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
