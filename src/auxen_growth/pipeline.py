import argparse
import logging
import sys
from dataclasses import dataclass

from sqlalchemy import text

from . import db
from .config import ROOT
from .gates import load_gates
from .ingest import auxen_files, retail
from .quality import checks, kpi_alerts
from .report import snapshot
from .stats import experiments
from .transform import marts

log = logging.getLogger("auxen_growth")


@dataclass
class StepResult:
    status: str = "success"
    counts: dict | None = None
    message: str | None = None


def init_db() -> None:
    """Create schemas and ops tables, copy gate numbers into the database, clean up crashed runs."""
    for path in sorted((ROOT / "sql").glob("0[0-2]_*.sql")):
        log.info("running %s", path.name)
        db.run_sql_file(path)

    gates = load_gates()
    cols = ", ".join(gates)  # keys were checked against a fixed list in gates.py
    vals = ", ".join(f":{k}" for k in gates)
    with db.get_engine().begin() as conn:
        conn.execute(text("DELETE FROM ops.gate_values"))
        conn.execute(text(f"INSERT INTO ops.gate_values ({cols}) VALUES ({vals})"), gates)

    stale = db.mark_stale_runs()
    run_id = db.start_run("init-db")
    db.finish_run(run_id, "success", None, f"schemas and ops tables ready; {stale} stale run(s) marked failed")


def not_built(stage: int):
    def _step(run_id: int) -> StepResult:
        return StepResult("skipped", None, f"not built yet (Stage {stage})")
    return _step


def ingest_auxen(run_id: int) -> StepResult:
    summary = auxen_files.ingest_all(run_id)
    if summary.aborted:
        others = "; ".join(r.describe() for r in summary.results if r.status != "missing")
        raise auxen_files.IngestError(" | ".join(summary.aborted) + (f"  (other files: {others})" if others else ""))
    return StepResult(summary.status, summary.counts, summary.message)


def ingest_retail(run_id: int) -> StepResult:
    result = retail.ingest_retail(run_id)
    status = "success" if result.status == "loaded" else "skipped"
    return StepResult(status, result.counts, result.message)


def build_marts(run_id: int) -> StepResult:
    result = marts.build_marts(run_id)
    return StepResult(result.status, None, result.message)


def dq(run_id: int) -> StepResult:
    summary = checks.run_all(run_id)   # raises DataQualityError (after saving the results) if any error-level check fails
    return StepResult("success", None, summary.message)

def kpi_alert_step(run_id: int) -> StepResult:
    summary = kpi_alerts.evaluate(run_id)
    return StepResult(summary.status, None, summary.message)

def snapshot_step(run_id: int) -> StepResult:
    result = snapshot.write_snapshot(run_id)
    return StepResult(result.status, None, result.message)

def experiment(run_id: int) -> StepResult:
    result = experiments.run_experiment("EXP-001")
    return StepResult("success", None, result.message)
# Real steps replace the not_built() lines as we build them in later stages.
STEPS = {
    "ingest-auxen": ingest_auxen,
    "ingest-retail": ingest_retail,
    "build-marts": build_marts,
    "dq": dq,
    "kpi-alerts": kpi_alert_step,
    "experiment": experiment,
    "snapshot": snapshot_step,
    "report": not_built(19),
}
ALL_ORDER = ["init-db", *STEPS]


def run_step(name: str) -> None:
    if name == "init-db":
        init_db()
        return
    run_id = db.start_run(name)
    try:
        result = STEPS[name](run_id)
        db.finish_run(run_id, result.status, result.counts, result.message)
        log.info("%s: %s %s", name, result.status, result.message or "")
    except Exception as exc:
        db.finish_run(run_id, "failed", None, f"{type(exc).__name__}: {exc}"[:500])
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m auxen_growth.pipeline")
    parser.add_argument("step", choices=[*ALL_ORDER, "all"], help="which step to run ('all' runs every step in order)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        for name in (ALL_ORDER if args.step == "all" else [args.step]):
            run_step(name)
    except Exception as exc:
        log.error("step failed: %s: %s", type(exc).__name__, exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
