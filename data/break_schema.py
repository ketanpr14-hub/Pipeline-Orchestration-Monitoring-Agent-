"""Failure 2: the e-commerce team renames a column upstream without telling anyone.

    python data/break_schema.py

orders.cust_id becomes customer_id. Every row still arrives and the extract reports
SUCCESS, so nothing looks wrong at the source; but sql/01_clean_orders.sql reads cust_id,
so clean_orders, daily_revenue and the dashboard all fail from here down.
Safe to run twice; undo with `python data/reset.py`.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import db  # noqa: E402

if not db.DB_PATH.exists():
    sys.exit("No database yet. Run `python data/reset.py` first.")

with db.connect() as con:
    columns = {row[0] for row in con.execute("DESCRIBE orders").fetchall()}
    if "cust_id" not in columns:
        print("Schema already broken: orders has customer_id instead of cust_id.")
        sys.exit(0)
    con.execute("ALTER TABLE orders RENAME COLUMN cust_id TO customer_id")
    # The load itself succeeds. The only trace is a new schema version in the extract log.
    con.execute("""
        UPDATE load_log
        SET message = 'e-commerce extract finished OK (source schema v15, previously v14)'
        WHERE source = 'ecommerce' AND run_at = $now
    """, {"now": db.NOW})

print("Schema change: orders.cust_id renamed to customer_id. The extract still reports SUCCESS.")
