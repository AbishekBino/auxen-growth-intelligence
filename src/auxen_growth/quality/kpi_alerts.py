"""kpi-alerts: read the alert rules' results from mart.v_kpi_alerts and keep a record of every check in ops.kpi_alert_log.

The view does the maths (as-of date comes from the data, small-n guard included). This module saves what the view
said for this run, so you can see over time what fired and what did not. A fired alert is information, not a
pipeline failure: the step still finishes as success.
"""
from dataclasses import dataclass, field

from sqlalchemy import text

from .. import db


@dataclass
class AlertSummary:
    status: str                      # success | skipped
    checked: int = 0
    fired: list[str] = field(default_factory=list)
    message: str = ""


def evaluate(run_id: int) -> AlertSummary:
    """Save one log row per active threshold for this run. Running it again for the same run replaces its rows."""
    with db.get_engine().begin() as conn:
        if conn.execute(text("SELECT to_regclass('mart.v_kpi_alerts')")).scalar() is None:
            return AlertSummary("skipped", message="mart.v_kpi_alerts does not exist yet; run build-marts first")
        rows = conn.execute(text(
            "SELECT metric, current_value, previous_value, threshold, n, fired FROM mart.v_kpi_alerts ORDER BY metric"
        )).mappings().all()
        if not rows:
            return AlertSummary("skipped", message="no active thresholds in ops.kpi_threshold (run build-marts to load config/kpi_thresholds.csv)")
        conn.execute(text("DELETE FROM ops.kpi_alert_log WHERE run_id = :run"), {"run": run_id})
        conn.execute(
            text("INSERT INTO ops.kpi_alert_log (run_id, metric, current_value, previous_value, threshold, n, fired) "
                 "VALUES (:run, :metric, :current_value, :previous_value, :threshold, :n, :fired)"),
            [{"run": run_id, **dict(r)} for r in rows])
    fired = [r["metric"] for r in rows if r["fired"]]
    message = f"{len(rows)} KPI check(s) logged; " + (f"FIRED: {', '.join(fired)}" if fired else "none fired")
    return AlertSummary("success", len(rows), fired, message)
