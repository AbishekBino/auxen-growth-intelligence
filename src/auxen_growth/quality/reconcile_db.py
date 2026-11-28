"""Reconciliation checks R-01 to R-07, R-09 and R-09b (blueprint Section 22): totals must agree from step to step.

The SQL lives in sql/dq/reconcile.sql (Auxen) and sql/dq/reconcile_retail.sql (retail) so it can be read on its own.
"""
from ..config import ROOT
from .results import CheckResult, run_sql_checks

DQ_DIR = ROOT / "sql" / "dq"


def run_reconciliation(has_retail: bool) -> list[CheckResult]:
    results = run_sql_checks(DQ_DIR / "reconcile.sql")
    if has_retail:
        results += run_sql_checks(DQ_DIR / "reconcile_retail.sql")
    return results
