import os

# Tests must NEVER touch your real database. This line runs before any code reads the settings.
os.environ["POSTGRES_DB"] = "auxen_growth_test"

import psycopg  # noqa: E402
import pytest  # noqa: E402
from sqlalchemy import text  # noqa: E402

from auxen_growth.config import get_settings  # noqa: E402
from auxen_growth.db import get_engine  # noqa: E402
from auxen_growth.pipeline import main  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def ensure_test_database():
    """Create the separate test database once, then build its schemas and tables."""
    s = get_settings()
    with psycopg.connect(
        host=s.postgres_host, port=s.postgres_port, dbname="postgres",
        user=s.postgres_user, password=s.postgres_password, autocommit=True,
    ) as conn:
        exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (s.postgres_db,)).fetchone()
        if not exists:
            conn.execute(f'CREATE DATABASE "{s.postgres_db}"')
    assert main(["init-db"]) == 0


@pytest.fixture
def clean_db():
    """Empty the loadable tables of the TEST database before a test."""
    with get_engine().begin() as conn:
        assert conn.execute(text("SELECT current_database()")).scalar() == "auxen_growth_test"
        conn.execute(text(
            "TRUNCATE raw.auxen_project_costs, raw.auxen_projects, raw.auxen_posts, raw.auxen_leads, "
            "raw.retail_transactions, ops.file_load_log, ops.rejected_records, ops.record_change_log, "
            "ops.pipeline_run, ops.dq_result RESTART IDENTITY CASCADE"
        ))
        conn.execute(text("DROP TABLE IF EXISTS staging.stg_retail_lines"))
        conn.execute(text("DELETE FROM ops.cleaning_log"))
