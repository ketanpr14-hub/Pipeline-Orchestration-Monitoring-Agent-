"""One-glance health readout of the demo database. Run it before going on stage.

    python data/status.py

Exit code 0 if healthy, 1 if broken. The volume rule matches the plan for agent/checks.py:
today's orders vs the average of the same weekday and time over the last 8 weeks, times
the trading-calendar uplift on event days; flag if more than 30% below.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import db  # noqa: E402

EXPECTED_COLUMNS = ["order_id", "cust_id", "order_time", "amount_eur", "channel"]
THRESHOLD = 0.30

EXPECTED_SQL = """
WITH same_slot AS (
    SELECT order_time::DATE AS day, count(*) AS n
    FROM orders
    WHERE dayofweek(order_time) = dayofweek($now::TIMESTAMP)
      AND order_time::DATE BETWEEN $today::DATE - 56 AND $today::DATE - 7
      AND order_time::TIME < $now::TIME
    GROUP BY day
)
SELECT avg(n) * coalesce((SELECT expected_uplift FROM trading_calendar WHERE day = $today), 1)
FROM same_slot
"""


def main():
    if not db.DB_PATH.exists():
        print("No database. Run `python data/reset.py`.")
        return 1

    problems = []
    with db.connect(read_only=True) as con:
        rows = con.execute("SELECT count(*) FROM orders WHERE order_time::DATE = $today",
                           {"today": db.TODAY}).fetchone()[0]
        expected = con.execute(EXPECTED_SQL, {"now": db.NOW, "today": db.TODAY}).fetchone()[0]
        columns = [row[0] for row in con.execute("DESCRIBE orders").fetchall()]
        run = con.execute("SELECT status, rows_loaded, duration_s, message FROM load_log "
                          "WHERE source = 'ecommerce' AND run_at = $now", {"now": db.NOW}).fetchone()
        try:
            figure = con.execute("SELECT online_sales_eur FROM dashboard").fetchone()[0]
            dashboard = f"EUR {figure:,.0f} online sales today"
        except Exception as error:  # the schema break makes the view unreadable
            dashboard = f"ERROR  {str(error).splitlines()[0]}"

    gap = 1 - rows / expected
    if gap > THRESHOLD:
        problems.append("volume")
    missing = [c for c in EXPECTED_COLUMNS if c not in columns]
    extra = [c for c in columns if c not in EXPECTED_COLUMNS]
    if missing:
        problems.append("schema")

    print(f"Rivelle demo database, as of {db.NOW:%a %d %b %Y %H:%M}")
    print(f"  orders today      {rows:>8,}  expected ~{expected:,.0f}  ({-gap:+.0%})  {'FAIL' if 'volume' in problems else 'ok'}")
    print(f"  columns           {'FAIL  missing ' + ', '.join(missing) + (' / found ' + ', '.join(extra) if extra else '') if missing else 'ok'}")
    print(f"  07:00 extract     {run[0]}, {run[1]:,} rows in {run[2]}s: {run[3]}")
    print(f"  dashboard         {dashboard}")
    print(f"  => {'HEALTHY' if not problems else 'BROKEN (' + ', '.join(problems) + ')'}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
