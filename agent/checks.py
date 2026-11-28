"""The data checks the agent runs on the orders table after every load.

    from agent.checks import run_checks
    result = run_checks()
    result["ok"]       # False if any check fails
    result["checks"]   # one dict per check: key, name, ok (True / False / None = skipped), detail, short

They follow the "five pillars" of data observability that tools like Monte Carlo and dbt tests use:

    freshness   new orders are still arriving (latest order at most 15 min before the demo clock)
    volume      today's orders vs the average of the same weekday and time over the last 8 weeks,
                times the trading-calendar uplift (Black Friday = 66.1); flagged if more than 30%
                below (incomplete load) or above (duplicate or double load). Quentin's EXPECTED_SQL.
    schema      the 5 contract columns are present...
    types       ...with the contract types
    unique      no order_id appears twice (a retried load that inserts the same rows again)
    not_null    no empty order_id, cust_id, order_time, amount_eur or channel today
    values      amounts are above 0 and channel is 'store' or 'online'
    basket      today's average order value is within 0.5x-2x of the same slot on recent weekdays
                (catches prices loaded in cents, or a currency mix-up)
    lineage     which tables are affected is agent/dependencies.py, not a check

Also here: hourly_orders(), the same volume comparison hour by hour, for the chart on screen.

Limits were set from the healthy data: everything passes with a wide margin, so no false alarms.
Opens one read-only connection and closes it before returning (DuckDB locks the file).
"""

from data.db import NOW, TODAY, connect
from data.status import EXPECTED_COLUMNS, EXPECTED_SQL, THRESHOLD

EXPECTED_TYPES = {
    "order_id": "INTEGER",
    "cust_id": "INTEGER",
    "order_time": "TIMESTAMP",
    "amount_eur": "DOUBLE",
    "channel": "VARCHAR",
}
FRESHNESS_LIMIT_MIN = 15      # healthy data: latest order at 06:59:59, i.e. 0 min late
BASKET_RANGE = (0.5, 2.0)     # healthy data: EUR 86 today vs ~EUR 72 on recent Fridays (x1.2)

# Order of importance: the first failing one drives the scenario, the hold headline and the alert title.
NAMES = {
    "schema": "Schema: contract columns present",
    "volume": "Volume vs. expected (±30%)",
    "freshness": f"Freshness: new orders in the last {FRESHNESS_LIMIT_MIN} min",
    "unique": "Unique order_id",
    "types": "Column types match the contract",
    "not_null": "No empty values",
    "values": "Valid values (amount > 0, known channel)",
    "basket": "Average basket in normal range",
}

BASKET_SQL = """
SELECT
    (SELECT avg(amount_eur) FROM orders WHERE order_time::DATE = $today) AS today,
    (SELECT avg(amount_eur) FROM orders
     WHERE dayofweek(order_time) = dayofweek($now::TIMESTAMP)
       AND order_time::DATE BETWEEN $today::DATE - 56 AND $today::DATE - 7
       AND order_time::TIME < $now::TIME) AS usual
"""


def _fmt_late(minutes):
    hours, mins = divmod(int(minutes), 60)
    return f"{hours} h {mins} min" if hours else f"{mins} min"


def run_checks():
    checks = {}

    def add(key, ok, detail, short=None):
        checks[key] = {"key": key, "name": NAMES[key], "ok": ok, "detail": detail, "short": short or detail}

    with connect(read_only=True) as con:
        def one(sql, params=None):
            return con.execute(sql, params or {}).fetchone()

        today = {"today": TODAY}
        described = {row[0]: row[1] for row in con.execute("DESCRIBE orders").fetchall()}
        columns = list(described)
        rows = one("SELECT count(*) FROM orders WHERE order_time::DATE = $today", today)[0]
        expected = one(EXPECTED_SQL, {"now": NOW, "today": TODAY})[0]
        latest = one("SELECT max(order_time) FROM orders WHERE order_time::DATE = $today", today)[0]
        duplicates = one("SELECT count(*) - count(DISTINCT order_id) FROM orders")[0]
        extract = one("SELECT message FROM load_log WHERE source = 'ecommerce' AND run_at = $now", {"now": NOW})

        present = [c for c in EXPECTED_COLUMNS if c in columns]
        null_counts = {}
        if present:
            exprs = ", ".join(f'count(*) FILTER ("{c}" IS NULL)' for c in present)
            null_counts = dict(zip(present, one(f"SELECT {exprs} FROM orders WHERE order_time::DATE = $today", today)))
        bad_amounts = one("SELECT count(*) FROM orders WHERE order_time::DATE = $today AND amount_eur <= 0", today)[0] \
            if "amount_eur" in columns else None
        bad_channels = one("SELECT count(*) FROM orders WHERE order_time::DATE = $today "
                           "AND channel NOT IN ('store', 'online')", today)[0] if "channel" in columns else None
        basket_today, basket_usual = one(BASKET_SQL, {"now": NOW, "today": TODAY}) \
            if "amount_eur" in columns else (None, None)

    # schema
    missing = [c for c in EXPECTED_COLUMNS if c not in columns]
    extra = [c for c in columns if c not in EXPECTED_COLUMNS]
    if missing:
        found = ", ".join(extra) or "nothing"
        add("schema", False, f"column {', '.join(missing)} missing (found {found})",
            f"{missing[0]} → {extra[0]}" if extra else f"{missing[0]} missing")
    else:
        add("schema", True, "all 5 contract columns present")

    # volume
    gap = 1 - rows / expected if expected else 0.0  # 0.78 = 78% below; -1.0 = 100% above
    if gap > THRESHOLD:
        add("volume", False, f"orders {gap:.0%} below baseline ({rows:,} vs ~{expected:,.0f})",
            f"{rows:,} / ~{expected:,.0f} rows")
    elif gap < -THRESHOLD:
        add("volume", False, f"orders {-gap:.0%} above baseline ({rows:,} vs ~{expected:,.0f})",
            f"{rows:,} / ~{expected:,.0f} rows")
    else:
        add("volume", True, f"{rows:,} orders vs ~{expected:,.0f} expected ({-gap:+.0%})")

    # freshness
    if latest is None:
        add("freshness", False, "no orders at all today", "no orders today")
    else:
        late_min = (NOW - latest).total_seconds() / 60
        if late_min > FRESHNESS_LIMIT_MIN:
            add("freshness", False, f"no new orders since {latest:%H:%M} ({_fmt_late(late_min)} late)",
                f"last order {latest:%H:%M}")
        else:
            add("freshness", True, f"latest order at {latest:%H:%M:%S}")

    # unique
    if duplicates:
        add("unique", False, f"{duplicates:,} duplicate order_id values", f"{duplicates:,} duplicate IDs")
    else:
        add("unique", True, "no duplicate order_id")

    # types
    wrong_types = [f"{c} is {described[c]} (expected {t})" for c, t in EXPECTED_TYPES.items()
                   if c in described and described[c] != t]
    if wrong_types:
        add("types", False, "; ".join(wrong_types), "type changed")
    else:
        add("types", True, "types as in the contract" + (" (for the columns present)" if missing else ""))

    # not null
    nulls = {c: n for c, n in null_counts.items() if n}
    if nulls:
        add("not_null", False, ", ".join(f"{n:,} empty {c}" for c, n in nulls.items()), "empty values")
    else:
        add("not_null", True, "no empty values today" + (" (for the columns present)" if missing else ""))

    # values
    if bad_amounts is None or bad_channels is None:
        add("values", None, "skipped: a column it needs is missing")
    elif bad_amounts or bad_channels:
        parts = ([f"{bad_amounts:,} orders with amount ≤ 0"] if bad_amounts else []) + \
                ([f"{bad_channels:,} orders with an unknown channel"] if bad_channels else [])
        add("values", False, ", ".join(parts), "invalid values")
    else:
        add("values", True, "all amounts > 0, channels store/online")

    # basket
    if not basket_today or not basket_usual:
        add("basket", None, "skipped: no orders to compare")
    else:
        ratio = basket_today / basket_usual
        if not BASKET_RANGE[0] <= ratio <= BASKET_RANGE[1]:
            add("basket", False, f"average order EUR {basket_today:,.2f} vs usual EUR {basket_usual:,.2f} "
                                 f"(x{ratio:.1f})", f"basket x{ratio:.1f}")
        else:
            add("basket", True, f"EUR {basket_today:,.2f} vs usual EUR {basket_usual:,.2f} (x{ratio:.1f})")

    ordered = [checks[k] for k in NAMES]
    problems = [c["key"] for c in ordered if c["ok"] is False]
    # Keep the volume direction visible for the runner ("volume" = too few rows, "volume_high" = too many).
    problems = ["volume_high" if p == "volume" and gap < -THRESHOLD else p for p in problems]

    return {
        "ok": not problems,
        "problems": problems,                # failing check keys, most important first
        "checks": ordered,                   # every check, for the checklist on screen
        "row_count": int(rows),
        "expected_row_count": int(round(expected or 0)),
        "gap": gap,
        "missing_columns": missing,
        "unexpected_columns": extra,
        "extract_log": extract[0] if extract else None,
    }


def summary(result):
    """One line for the action log and the alert title, e.g.
    'orders 78% below baseline (12,000 vs ~54,962); no new orders since 00:47 (6 h 12 min late)'."""
    failed = [c["detail"] for c in result.get("checks", []) if c["ok"] is False]
    return "; ".join(failed) or "all checks passed"


def short_problem(result):
    """A few words for the pipeline diagram, from the most important failing check."""
    failed = [c for c in result.get("checks", []) if c["ok"] is False]
    if not failed:
        return ""
    volume = next((c for c in failed if c["key"] == "volume"), None)
    return (volume or failed[0])["short"]


HOURLY_SQL = """
WITH same_slot AS (
    SELECT order_time::DATE AS day, hour(order_time) AS h, count(*) AS n
    FROM orders
    WHERE dayofweek(order_time) = dayofweek($now::TIMESTAMP)
      AND order_time::DATE BETWEEN $today::DATE - 56 AND $today::DATE - 7
      AND order_time::TIME < $now::TIME
    GROUP BY day, h
),
baseline AS (
    SELECT h, sum(n) / (SELECT count(DISTINCT day) FROM same_slot)
              * coalesce((SELECT expected_uplift FROM trading_calendar WHERE day = $today), 1) AS expected
    FROM same_slot GROUP BY h
),
actual AS (
    SELECT hour(order_time) AS h, count(*) AS n FROM orders
    WHERE order_time::DATE = $today GROUP BY h
)
SELECT baseline.h, baseline.expected, coalesce(actual.n, 0) AS actual
FROM baseline LEFT JOIN actual USING (h) ORDER BY baseline.h
"""


def hourly_orders():
    """Cumulative orders by hour today vs. the expected baseline (the volume check, hour by hour).

    Returns [{"time": "00:00", "expected": 0, "actual": 0}, {"time": "01:00", ...}, ...] up to 07:00.
    Monitoring numbers only (row counts from the raw orders table); sales figures come from the pipeline.
    """
    with connect(read_only=True) as con:
        rows = con.execute(HOURLY_SQL, {"now": NOW, "today": TODAY}).fetchall()
    out = [{"time": "00:00", "expected": 0, "actual": 0}]
    expected = actual = 0.0
    for hour, exp, act in sorted(rows):
        expected += exp
        actual += act
        out.append({"time": f"{int(hour) + 1:02d}:00", "expected": round(expected), "actual": int(actual)})
    return out
