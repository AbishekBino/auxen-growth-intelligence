"""Run the retail cross-checks against the database you are connected to (tests T-12, T-13, T-14 and the retail half of T-16).

    python -m auxen_growth.analytics.retail_checks

Prints PASS or FAIL for each check and exits with 0 only when every check passes. Run it after build-marts on the real
retail file: the unit tests prove the checks work on made-up data, this proves the SQL on YOUR 1M-row data.
"""
from __future__ import annotations

import sys

from . import retail_cohort as cohort, retail_forecast as forecast, retail_pareto as pareto, retail_rfm as rfm
from .retail_data import RetailAnalyticsError, load_monthly_revenue, load_sales_lines


def run_checks(engine=None) -> list[tuple[str, bool, str]]:
    """Returns (check id, passed, detail) for each check."""
    lines = load_sales_lines(engine)
    results = []

    r = rfm.compare_with_sql(engine, lines)
    bad = {k: v for k, v in r.field_mismatches.items() if v}
    detail = f"{r.customers_pandas:,} customers, {len(r.segment_counts)} segments"
    if not r.passed:
        detail += f"; only in SQL {r.only_in_sql}, only in pandas {r.only_in_pandas}, differing fields {bad or 'none'}"
    results.append(("T-12 SQL RFM vs pandas RFM", r.passed, detail))

    c = cohort.compare_with_sql(engine, lines)
    detail = f"{c.cells_pandas:,} cohort cells; sample cohort {c.sampled_cohort} ({c.sampled_cohort_cells} cells)"
    if not c.passed:
        detail += f"; only in SQL {c.only_in_sql}, only in pandas {c.only_in_pandas}, differing cells {c.differing_cells}"
    results.append(("T-13 SQL cohort retention vs pandas", c.passed, detail))

    for entity in ("customers", "products"):
        p = pareto.compare_with_sql(entity, engine, lines)
        detail = (f"{p.entities_pandas:,} {entity}; share of revenue from the top 20% of {entity}: "
                  f"SQL {p.share_at_20_sql:.4f}, pandas {p.share_at_20_pandas:.4f}")
        if not p.passed:
            detail += (f"; differing revenue {p.differing_revenue}, differing class {p.differing_class}, "
                       f"largest share gap {p.max_share_gap:.2e}, same order {p.order_identical}")
        results.append((f"T-14 SQL Pareto vs pandas ({entity})", p.passed, detail))

    n_customers = len(rfm.customer_table(lines))
    gate = rfm.rfm_gate(n_customers)
    results.append(("T-16 retail passes the RFM gate", gate.passed, gate.message))
    months = forecast.complete_months(load_monthly_revenue(engine))
    gate = forecast.forecast_gate(len(months))
    results.append(("T-16 retail passes the forecast gate", gate.passed, gate.message))
    return results


def main(argv=None) -> int:
    try:
        results = run_checks()
    except RetailAnalyticsError as exc:
        print(f"Cannot run: {exc}")
        return 2
    for name, passed, detail in results:
        print(f"{'PASS' if passed else 'FAIL'}  {name}: {detail}")
    return 0 if all(passed for _, passed, _ in results) else 1


if __name__ == "__main__":
    sys.exit(main())
