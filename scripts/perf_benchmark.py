"""Time the retail cases with and without indexes and write docs/performance_report.md.

Run from the project folder:  python scripts/perf_benchmark.py
"""
from auxen_growth.analytics.perf import main

if __name__ == "__main__":
    raise SystemExit(main())
