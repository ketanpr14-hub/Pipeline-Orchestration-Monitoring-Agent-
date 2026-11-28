"""Shared settings for the Rivelle demo database.

Everything that touches data/rivelle.duckdb should get its path, its clock and its
connection from here, so the scripts, the checks and the app all agree.

    from data.db import connect, NOW, TODAY      # from the repo root (runner, app)
    import db                                    # from scripts inside data/
"""

import time
from datetime import datetime
from pathlib import Path

import duckdb

DATA_DIR = Path(__file__).resolve().parent
REPO_DIR = DATA_DIR.parent
SQL_DIR = REPO_DIR / "sql"

DB_PATH = DATA_DIR / "rivelle.duckdb"          # the live database everyone reads (contract.md)
SNAPSHOT_PATH = DATA_DIR / ".healthy.duckdb"   # pristine copy that reset.py restores from

# The demo is frozen at 07:00 on Black Friday 2026. Use NOW, never datetime.now():
# the pitch happens on a different day, and after a partial load the latest order
# in the table is no longer "now".
NOW = datetime(2026, 11, 27, 7, 0)
TODAY = NOW.date()

# The SQL pipeline, in dependency order. Each file builds one view on top of the previous one.
PIPELINE = ["01_clean_orders.sql", "02_daily_revenue.sql", "03_dashboard.sql"]


def connect(path=DB_PATH, read_only=False, wait_s=5.0):
    """Opens the database, waiting briefly if another process holds the write lock.

    DuckDB lets only one process write at a time. The app should open a connection,
    run its query and close it straight away (use `with connect(read_only=True) as con:`),
    so the break and reset buttons never find the file locked.
    """
    deadline = time.monotonic() + wait_s
    while True:
        try:
            return duckdb.connect(str(path), read_only=read_only)
        except duckdb.IOException as error:
            if "lock" not in str(error).lower() or time.monotonic() > deadline:
                raise
            time.sleep(0.2)
