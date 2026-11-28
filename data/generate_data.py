"""Builds Rivelle's fake sales database: data/rivelle.duckdb.

    python data/generate_data.py

What is in it
    orders            60 days of orders (contract.md, section 2), ending Black Friday 07:00
    load_log          one row per extract run; the evidence the agent reads
    trading_calendar  planned event days, so the checks know Black Friday is meant to be huge
    clean_orders, daily_revenue, dashboard
                      views built by sql/01..03, in that order

How the data behaves (fixed seed 42, so every run is identical)
    online   quiet at night, a lunch bump, a big evening peak (19:00-22:00)
    stores   open 09:00-20:00 Monday to Saturday, closed on Sunday; busy at lunch and after work
    weekends Saturday is the big store day, Sunday evening the big online day
    trend    volume grows about 12% from October into November
    BF week  early online deals from Monday 23 November
    Black Friday (27 Nov)  online deals open at midnight; about 55,000 orders by 07:00
    test orders  internal QA accounts (cust_id 999001-999012) place EUR 0.01 / 1.00 orders
                 during office hours; sql/01_clean_orders.sql removes them
"""

import os
import sys
import time
from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import db  # noqa: E402

SEED = 42
DAYS = 60
BLACK_FRIDAY_ORDERS = 55_000  # target for 00:00-07:00 on Black Friday
QA_ACCOUNTS = np.arange(999_001, 999_013)

# Orders per normal weekday at the start of the period, by channel.
BASE_DAILY = {"online": 13_000, "store": 7_000}

# Share of a day's orders falling in each hour (00..23). Each list sums to 1.
ONLINE_HOURS = np.array([
    1.6, 0.9, 0.5, 0.3, 0.3, 0.5, 1.2, 2.4,      # 00-07  night, then people wake up
    3.4, 4.0, 4.3, 4.8, 6.4, 6.2, 4.6, 4.2,      # 08-15  lunch bump at 12-13
    4.3, 4.6, 5.2, 7.2, 8.4, 8.6, 6.8, 3.3,      # 16-23  evening peak 19-22
])
ONLINE_HOURS = ONLINE_HOURS / ONLINE_HOURS.sum()

STORE_HOURS = np.array([
    0, 0, 0, 0, 0, 0, 0, 0, 0,                   # 00-08  closed
    4.0, 6.5, 8.5, 12.0, 12.5, 9.0, 7.5,         # 09-15  lunch peak 12-13
    8.0, 10.5, 11.5, 10.0,                       # 16-19  after work
    0, 0, 0, 0,                                  # 20-23  closed
], dtype=float)
STORE_HOURS = STORE_HOURS / STORE_HOURS.sum()

# Day-of-week multipliers, Monday=0 .. Sunday=6. Stores are closed on Sunday.
ONLINE_WEEKDAY = np.array([1.00, 0.95, 0.98, 1.00, 1.06, 1.22, 1.38])
STORE_WEEKDAY = np.array([0.85, 0.90, 0.95, 0.97, 1.12, 1.75, 0.00])

# Black Friday, 00:00-07:00: deals drop at midnight, then a second wave as people wake up.
BLACK_FRIDAY_HOURS = np.array([27.0, 18.0, 11.0, 7.5, 6.0, 9.0, 21.5])
BLACK_FRIDAY_HOURS = BLACK_FRIDAY_HOURS / BLACK_FRIDAY_HOURS.sum()


def _day_multiplier(day, channel, rng):
    """Growth trend, Black Friday week deals and a little day-to-day noise."""
    t = (day - (db.TODAY - timedelta(days=DAYS - 1))).days / (DAYS - 1)
    trend = 1.0 + 0.12 * t
    early_deals = 1.0
    if db.TODAY - timedelta(days=4) <= day < db.TODAY:  # Mon 23 - Thu 26 Nov
        early_deals = 1.35 if channel == "online" else 1.10
    return trend * early_deals * rng.lognormal(0.0, 0.06)


def _orders(rng):
    """Returns the orders table as a DataFrame with exactly the contract.md columns."""
    first_day = db.TODAY - timedelta(days=DAYS - 1)
    blocks = []  # (start of hour, channel, number of orders, basket median in EUR)

    for i in range(DAYS):
        day = first_day + timedelta(days=i)
        midnight = pd.Timestamp(day)

        if day == db.TODAY:  # Black Friday: only the online rush up to 07:00 exists so far
            for hour, n in enumerate(rng.multinomial(rng.poisson(BLACK_FRIDAY_ORDERS), BLACK_FRIDAY_HOURS)):
                blocks.append((midnight + pd.Timedelta(hours=hour), "online", n, 74.0))
            continue

        for channel, hours, weekday, basket in (
            ("online", ONLINE_HOURS, ONLINE_WEEKDAY, 62.0),
            ("store", STORE_HOURS, STORE_WEEKDAY, 48.0),
        ):
            expected = BASE_DAILY[channel] * weekday[day.weekday()] * _day_multiplier(day, channel, rng)
            for hour, n in enumerate(rng.poisson(expected * hours)):
                if n:
                    blocks.append((midnight + pd.Timedelta(hours=hour), channel, n, basket))

    starts = np.repeat(np.array([b[0] for b in blocks], dtype="datetime64[s]"), [b[2] for b in blocks])
    channels = np.repeat([b[1] for b in blocks], [b[2] for b in blocks])
    baskets = np.repeat([b[3] for b in blocks], [b[2] for b in blocks])
    n = len(starts)

    order_time = starts + rng.integers(0, 3600, n).astype("timedelta64[s]")
    # Basket sizes are skewed: most orders are small, a few are large.
    amount = np.round(np.clip(rng.lognormal(np.log(baskets), 0.55), 4.90, 1_500.0), 2)
    # A loyal core of customers orders more often than the long tail.
    cust_id = (420_000 * rng.random(n) ** 1.6).astype(np.int32) + 1

    orders = pd.DataFrame({"order_time": order_time, "cust_id": cust_id, "amount_eur": amount, "channel": channels})
    orders = pd.concat([orders, _test_orders(rng, first_day)], ignore_index=True)
    orders = orders.sort_values("order_time", kind="stable").reset_index(drop=True)
    orders.insert(0, "order_id", np.arange(100_001, 100_001 + len(orders), dtype=np.int32))
    orders["channel"] = orders["channel"].astype(object)  # pandas 3 string dtype is unknown to older DuckDB
    return orders[["order_id", "cust_id", "order_time", "amount_eur", "channel"]]


def _test_orders(rng, first_day):
    """QA staff place fake online orders on weekdays, 09:00-18:00. They must never reach a report."""
    rows = []
    for i in range(DAYS - 1):  # nobody from QA is at work at midnight on Black Friday
        day = first_day + timedelta(days=i)
        if day.weekday() >= 5:
            continue
        n = rng.poisson(25)
        times = pd.Timestamp(day) + pd.to_timedelta(rng.integers(9 * 3600, 18 * 3600, n), unit="s")
        rows.append(pd.DataFrame({
            "order_time": times.values.astype("datetime64[s]"),
            "cust_id": rng.choice(QA_ACCOUNTS, n).astype(np.int32),
            "amount_eur": rng.choice([0.01, 1.00], n),
            "channel": "online",
        }))
    return pd.concat(rows, ignore_index=True)


def _write_load_log(con):
    """The extract runs behind the orders table:
        ecommerce  07:00 morning run (orders since midnight, feeds the morning dashboard)
                   and 00:15 nightly run (the whole previous day)
        stores     21:30, after the shops close
    Extract time grows with volume and the timeout is 300 s. Black Friday's healthy morning
    run takes 280 s, close to the limit, which is what makes the timeout believable."""
    con.execute("""
        CREATE TABLE load_log (
            run_at TIMESTAMP, source VARCHAR, status VARCHAR,
            rows_loaded INTEGER, duration_s INTEGER, message VARCHAR
        )""")
    con.execute("""
        INSERT INTO load_log
        WITH morning AS (
            SELECT order_time::DATE + INTERVAL 7 HOUR AS run_at, count(*) AS n
            FROM orders WHERE channel = 'online' AND order_time::TIME < TIME '07:00' GROUP BY 1
        ), nightly AS (
            SELECT order_time::DATE + INTERVAL 1455 MINUTE AS run_at, count(*) AS n
            FROM orders WHERE channel = 'online' GROUP BY 1
        ), stores AS (
            SELECT order_time::DATE + INTERVAL 1290 MINUTE AS run_at, count(*) AS n
            FROM orders WHERE channel = 'store' GROUP BY 1
        )
        SELECT run_at, 'ecommerce', 'SUCCESS', n, (60 + n / 250)::INTEGER, 'e-commerce extract finished OK'
        FROM (SELECT * FROM morning UNION ALL SELECT * FROM nightly) WHERE run_at <= $now
        UNION ALL
        SELECT run_at, 'stores', 'SUCCESS', n, (20 + n / 400)::INTEGER, 'store POS extract finished OK'
        FROM stores
        ORDER BY run_at
    """, {"now": db.NOW})


def _write_trading_calendar(con):
    """The trading team's planned event days. For Black Friday the uplift is calibrated on the
    same baseline the checks use: the average of the last 8 Fridays, 00:00-07:00."""
    baseline = con.execute("""
        SELECT avg(n) FROM (
            SELECT order_time::DATE AS day, count(*) AS n FROM orders
            WHERE dayofweek(order_time) = dayofweek($now::TIMESTAMP)
              AND order_time::DATE BETWEEN $today::DATE - 56 AND $today::DATE - 7
              AND order_time::TIME < $now::TIME
            GROUP BY 1)
    """, {"now": db.NOW, "today": db.TODAY}).fetchone()[0]
    con.execute("CREATE TABLE trading_calendar (day DATE, event VARCHAR, expected_uplift DOUBLE)")
    con.execute("INSERT INTO trading_calendar VALUES ($day, 'Black Friday', $uplift)",
                {"day": db.TODAY, "uplift": round(BLACK_FRIDAY_ORDERS / baseline, 1)})


def run_pipeline(con):
    """Applies sql/01..03 in order (orders -> clean_orders -> daily_revenue -> dashboard)."""
    for name in db.PIPELINE:
        con.execute((db.SQL_DIR / name).read_text())


def build(path=db.DB_PATH):
    """Builds a complete, healthy database at `path`, replacing it in one step."""
    path = Path(path)
    tmp = path.with_name(path.name + ".building")
    for leftover in (tmp, Path(f"{tmp}.wal")):
        leftover.unlink(missing_ok=True)

    rng = np.random.default_rng(SEED)
    orders = _orders(rng)

    con = db.connect(tmp)
    con.execute("""
        CREATE TABLE orders (
            order_id INTEGER, cust_id INTEGER, order_time TIMESTAMP,
            amount_eur DOUBLE, channel VARCHAR
        )""")
    con.register("orders_df", orders)
    con.execute("INSERT INTO orders SELECT * FROM orders_df")
    con.unregister("orders_df")
    _write_load_log(con)
    _write_trading_calendar(con)
    run_pipeline(con)
    con.execute("CHECKPOINT")
    con.close()

    Path(f"{path}.wal").unlink(missing_ok=True)  # a stale WAL would be replayed onto the new file
    os.replace(tmp, path)
    return len(orders)


if __name__ == "__main__":
    started = time.perf_counter()
    rows = build()
    print(f"Built {db.DB_PATH.relative_to(db.REPO_DIR)}: {rows:,} orders in {time.perf_counter() - started:.1f}s")
