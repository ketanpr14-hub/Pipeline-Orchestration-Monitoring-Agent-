# Handoff notes

## Block 2 → Shusei (from Quentin): data and failure scripts

**Status: done.** Everything runs with `python <file>` from the repo root.

### Start here

```bash
pip install -r requirements.txt
python data/reset.py      # builds data/rivelle.duckdb (first run ~1 s, after that ~0.3 s)
python data/status.py     # one-glance health check, exit code 0 = healthy
```

The database is **not committed** (it's ~12 MB and changes on every button click, so it would cause merge conflicts). `reset.py` rebuilds the identical file on any laptop (seed 42).

### The buttons and what you should see

| Command | Today's orders | Dashboard (`SELECT * FROM dashboard`) | 07:00 extract in `load_log` |
| --- | --- | --- | --- |
| `python data/reset.py` | **55,128** | EUR 4,734,506 | SUCCESS, 281 s |
| `python data/break_partial_load.py` | **12,000** | EUR 1,026,556 (78% too low, wrong but *looks* plausible) | TIMEOUT, 300 s |
| `python data/break_schema.py` | 55,128 | **Binder Error: cust_id not found** | SUCCESS (schema v15, was v14) |

Both break scripts are safe to click twice. `reset.py` fixes any combination of breaks.

### Dependency map (for `agent/dependencies.py`)

```python
DEPENDENCIES = {
    "orders":        ["clean_orders"],                  # sql/01_clean_orders.sql
    "clean_orders":  ["daily_revenue"],                 # sql/02_daily_revenue.sql
    "daily_revenue": ["dashboard", "demand_forecast"],  # sql/03_dashboard.sql; demand_forecast is named only, not built
}
```

All three are **views**, so a break shows on the dashboard instantly, with no pipeline run needed.

### Three things that will bite you if you skip them

1. **Never keep a DuckDB connection open in the app.** DuckDB allows one writer per file, and even an open *read-only* connection blocks the break scripts. Open, query, close:
   ```python
   from data.db import connect
   with connect(read_only=True) as con:
       figure = con.execute("SELECT online_sales_eur FROM dashboard").fetchone()[0]
   ```
   Don't cache the connection in `st.cache_resource`.
2. **Use `NOW` / `TODAY` from `data/db.py`, never `datetime.now()`.** The demo is frozen at Fri 27 Nov 2026 07:00. The pitch is on another day, and after a partial load the latest order is ~01:00, so "latest order time" is not "now" either.
3. **The 8-week baseline alone won't catch Black Friday.** A normal Friday has ~832 orders by 07:00, so 12,000 would look 14× *above* normal. Multiply by the uplift in `trading_calendar` (66.1 for today) → expected ≈ 54,962. The exact query is `EXPECTED_SQL` in `data/status.py`; import it rather than rewriting it:
   ```python
   from data.status import EXPECTED_SQL
   expected = con.execute(EXPECTED_SQL, {"now": NOW, "today": TODAY}).fetchone()[0]
   ```

### Facts for `diagnose()`

```python
extract_log = con.execute(
    "SELECT message FROM load_log WHERE source = 'ecommerce' AND run_at = $now", {"now": NOW}
).fetchone()[0]
```
Partial load gives exactly the contract.md example: `e-commerce extract finished with status TIMEOUT after 300s`.
To detect the renamed column, compare `DESCRIBE orders` against the 5 contract columns (`status.py` does this).

### What's in the database

| Table / view | What it is |
| --- | --- |
| `orders` | Exactly the 5 contract columns and types. 1,364,208 rows, 29 Sep → 27 Nov 07:00 |
| `load_log` | One row per extract run (e-commerce 00:15 + 07:00, stores 21:30): `run_at, source, status, rows_loaded, duration_s, message` |
| `trading_calendar` | `day, event, expected_uplift`: one row, Black Friday |
| `clean_orders` → `daily_revenue` → `dashboard` | The SQL pipeline (views) |

Data shape, in case a judge asks: online has a lunch bump and an evening peak (19-22h); stores are open 09-20h Mon-Sat and **closed Sundays** (so Sundays have no store row, which is not a bug); Saturday is the big store day, Sunday evening the big online day; +12% growth into November; early online deals from Mon 23 Nov; QA test orders (cust_id 999001+, EUR 0.01/1.00, weekday office hours) are removed by `01_clean_orders.sql`.

### For Jo, Elvira and Zoe: the numbers

The partial load makes the dashboard **78% too low** (EUR 4.73M → EUR 1.03M; 55,128 → 12,000 orders). The plan's slide 1 says "down 70%". Use **78%** everywhere so the slides, script and app match.

### Not done / known limits

- The healthy extract takes 281 s against a 300 s timeout. That's on purpose, so the timeout story holds up.
- On Windows, `reset.py` can't replace the file while another process has it open. Fine on Mac.
