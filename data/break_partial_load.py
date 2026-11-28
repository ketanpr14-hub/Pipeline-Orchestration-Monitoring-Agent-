"""Failure 1: the e-commerce extract times out on Black Friday morning.

    python data/break_partial_load.py

Only the first 12,000 of today's orders make it into the table (the extract stopped early,
so it is the earliest orders that survive), and the 07:00 run is logged as TIMEOUT.
The dashboard immediately shows online sales about 78% too low.
Safe to run twice; undo with `python data/reset.py`.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import db  # noqa: E402

KEEP = 12_000
TIMEOUT_S = 300

if not db.DB_PATH.exists():
    sys.exit("No database yet. Run `python data/reset.py` first.")

with db.connect() as con:
    before = con.execute("SELECT count(*) FROM orders WHERE order_time::DATE = $d", {"d": db.TODAY}).fetchone()[0]
    con.execute("""
        DELETE FROM orders
        WHERE order_time::DATE = $d
          AND order_id NOT IN (
              SELECT order_id FROM orders WHERE order_time::DATE = $d
              ORDER BY order_time, order_id LIMIT $keep)
    """, {"d": db.TODAY, "keep": KEEP})
    con.execute("""
        UPDATE load_log
        SET status = 'TIMEOUT', rows_loaded = $keep, duration_s = $t,
            message = 'e-commerce extract finished with status TIMEOUT after ' || $t || 's'
        WHERE source = 'ecommerce' AND run_at = $now
    """, {"keep": KEEP, "t": TIMEOUT_S, "now": db.NOW})
    after = con.execute("SELECT count(*) FROM orders WHERE order_time::DATE = $d", {"d": db.TODAY}).fetchone()[0]

print(f"Partial load: today's orders {before:,} -> {after:,}. 07:00 e-commerce extract logged as TIMEOUT.")
