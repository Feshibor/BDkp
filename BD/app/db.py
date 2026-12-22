import os
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[1]
SQL = ROOT / "sql"


def connect(dbname=None):
    return psycopg.connect(
        dbname=dbname or os.environ["PGDATABASE"], user="virazh_app",
        password=os.environ["APP_PASSWORD"], connect_timeout=6,
        options="-c search_path=rental,pg_catalog -c timezone=Europe/Moscow "
                "-c statement_timeout=15000 -c lock_timeout=5000",
        row_factory=dict_row,
    )
