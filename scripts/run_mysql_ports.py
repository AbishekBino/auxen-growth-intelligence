"""Run the five MySQL ports and compare them with PostgreSQL.

Start MySQL first:  docker compose --profile ports up -d
Then run:           python scripts/run_mysql_ports.py
"""
from auxen_growth.analytics.ports import main

if __name__ == "__main__":
    raise SystemExit(main())
