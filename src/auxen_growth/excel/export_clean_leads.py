"""Writes excel/auxen_leads_clean.csv: one tidy row per lead, the file the owner's Power Query connects to (Stage 15b).

    python -m auxen_growth.excel.export_clean_leads

The numbers come from the warehouse (mart.fact_lead), so build-marts must have run. The file holds pseudonymised lead ids and
dates but no names. Keep it out of GitHub (see .gitignore lines in excel/BUILD_GUIDE.md).
"""
import csv
import logging
from pathlib import Path

from sqlalchemy import text

from .. import db
from ..config import ROOT

OUT_PATH = ROOT / "excel" / "auxen_leads_clean.csv"
COLUMNS = ["lead_id", "created_date", "source", "channel_group", "service_interest", "client_type", "qualified", "outcome",
           "outcome_date", "days_to_close", "is_decided", "won", "cohort_revenue_inr"]

SQL = """
SELECT f.lead_id, f.created_date, c.channel_code AS source, c.channel_group, s.service_code AS service_interest,
       COALESCE(f.client_type, 'unknown') AS client_type, f.qualified_flag::int AS qualified, f.outcome, f.outcome_date,
       f.days_to_close, f.is_decided::int AS is_decided, (f.outcome = 'won')::int AS won, f.revenue_inr AS cohort_revenue_inr
FROM mart.fact_lead f
JOIN mart.dim_channel c USING (channel_key)
JOIN mart.dim_service s USING (service_key)
ORDER BY f.created_date, f.lead_id
"""

log = logging.getLogger("auxen_growth")


class ExportError(Exception):
    """A setup problem the owner can fix. The message says how."""


def export_clean_leads(out_path: Path = OUT_PATH) -> int:
    """Write the CSV and return the number of rows."""
    with db.get_engine().connect() as conn:
        if conn.execute(text("SELECT to_regclass('mart.fact_lead')")).scalar() is None:
            raise ExportError("mart.fact_lead does not exist yet. Run: python -m auxen_growth.pipeline build-marts")
        rows = conn.execute(text(SQL)).all()
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(COLUMNS)
        for r in rows:
            writer.writerow(["" if v is None else (v.isoformat() if hasattr(v, "isoformat") else v) for v in r])
    return len(rows)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        n = export_clean_leads()
    except ExportError as exc:
        log.error("%s", exc)
        return 1
    log.info("wrote %d lead(s) to %s", n, OUT_PATH)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
