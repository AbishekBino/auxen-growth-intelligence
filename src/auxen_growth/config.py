from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# src/auxen_growth/config.py -> parents[2] is the project folder
ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    postgres_user: str = "auxen"
    postgres_password: str
    postgres_db: str = "auxen_growth"
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    internal_hourly_rate_inr: float = 500
    random_seed: int = 42
    criteo_sample_rows: int = 1_500_000  # Stage 11 benchmark notebook
    # Only used by the MySQL ports (Stage 10), through the Docker "ports" profile
    mysql_host: str = "localhost"
    mysql_port: int = 3307
    mysql_root_password: str = "change_me_too"
    mysql_database: str = "auxen_ports"


@lru_cache
def get_settings() -> Settings:
    return Settings()
