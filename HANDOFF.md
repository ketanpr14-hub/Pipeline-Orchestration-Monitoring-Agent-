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

---

## Block 3 → Jo (from Shusei): the demo app

**Status: done in offline mode.** Both scenarios run end to end in the app. A 10-run loop (5 of each) passed, about 1.8 s per scenario, on Windows with the app open. **Live API mode is not tested yet** (no `ANTHROPIC_API_KEY` on my laptop). With a key in `.env` and the Offline switch off, `diagnose()` calls Claude; if the call fails, it falls back to "request_approval" and the demo still finishes through Approve.

### Start

```bash
pip install -r requirements.txt
python data/reset.py
streamlit run app/app.py        # opens http://localhost:8501
```

### What's on the page (wide layout, light theme, built for the projector)

1. **Header bar**: Rivelle, the demo clock (Fri 27 Nov 2026 07:00), and a pill showing whether the agent is ON or OFF.
2. **Controls**: 🤖 Monitoring agent switch (starts **off**), Break: partial load, Break: schema change, Reset.
3. **Results strip**: *Wrong numbers shown to the business*, *Time until the problem was caught*, *Time until the right number was back*, measured live from the action log. With the agent off it shows "not caught / still wrong" next to the case timings (11:00 / 16:00).
4. **Data pipeline**: `ecommerce_extract → orders → clean_orders → daily_revenue → dashboard + demand_forecast`. With the agent off every box stays green ("scheduler says success", which is the problem). With the agent on, the source turns **red**, everything downstream turns **amber "held"**, and all boxes go back to green once fixed.
5. **Left, "📊 Sales figure"**: the big figure (or **On hold** / **Dashboard error**) and, below it, the monitoring chart of today's orders hour by hour against the **expected baseline** (both lines always shown; the actual line turns red when a check fails). A partial load flat-lines at 12,000. "Expected" is not a forecast model: it's the average of the last 8 Fridays at the same hour × the Black Friday uplift (66.1, from `trading_calendar`), recalculated every time the check runs.
6. **Right, "🤖 Monitoring agent"**: a **checklist of 8 data checks** (all greyed "not checked" with the agent off; green ✅ / red ❌ with it on), the agent's live steps, its alert styled as a Slack message (cause, impact, proposed action, evidence, explanation, **Approve fix**), and the action log as a timeline, newest first.
7. **Sidebar** (the `>>` at top left, collapsed so the audience doesn't see it): Offline mode and the pause between agent steps (default 1 s, so the panel can follow).

### Button order and what "correct" looks like

**Scenario 1, before (agent off)**
1. Reset → €4,734,506, 55,128 orders, +0% vs. expected.
2. Break: partial load → **€1,026,556**, 12,000 orders, **−78%** in red. This is the wrong number the business would act on (in the case, Marketing raises promo spend).

**Scenario 1, after (agent on)**
3. Reset, then switch the agent **on**.
4. Break: partial load → figure turns to **On hold** at once. Log: `detect` → `hold` → `diagnose` → `rerun` → `release`. Figure is back to **€4,734,506**, alert card says ✅ Resolved, action `rerun`, evidence `high`.

**Scenario 2, human in the loop (agent on)**
5. Break: schema change → **On hold: data structure changed**. The orders chart looks normal here (all rows arrived; a column was renamed), and the checklist shows only Schema ❌. Log: `detect` → `hold` → `diagnose` → `request_approval`. Alert card says 🙋 Waiting for your approval, with an **Approve fix** button.
6. Ask the panel "Would you approve this?", then click **Approve fix** → `approve` → `release`. Figure back to €4,734,506.

Always click **Reset** between runs.

### Measuring the 3 numbers

- **Wrong figures shown:** without the agent, 1 (step 2); with the agent, 0 (the figure goes straight from correct to On hold to correct).
- **Break → alert** and **break → correct figure:** read them off the results strip (or `elapsed_s` in `action_log.json`). The clock starts at the Break click. For raw speed, set the pause to 0 in the sidebar first. With the default 1 s pause the strip says so under the number.

### Files

| File | What it does |
| --- | --- |
| `agent/checks.py` | `run_checks()`: 8 checks, see "The checks" below. `hourly_orders()`: the data for the chart |
| `agent/dependencies.py` | Quentin's map + `downstream("orders")` |
| `agent/runner.py` | `monitor()`, `approve()`, `demo_reset()`, `break_data()`. Also `python -m agent.runner [approve]` |
| `app/app.py` | The Streamlit page |
| `agent_state.json`, `action_log.json` | Runtime state, git-ignored, cleared by Reset |

How it behaves: the hold happens **before** the agent is called. The runner only auto-fixes when the agent says `rerun` **and** evidence is `high`; anything else waits for Approve. In the demo, "rerun" and "Approve fix" both run `reset.py`. If the check still fails after a fix, the hold stays and it asks for approval.

The hold headline depends on the first failing check, e.g. "data incomplete" (too few rows), "data structure changed" (renamed column or type), "data is late" (freshness), "duplicate orders", "unusual data volume" (too many rows).

Where each number comes from: the **sales figure** is calculated by Quentin's SQL pipeline (`dashboard` view) and the app only displays it. The **checks, the expected baseline and the orders chart** are monitoring numbers calculated in `agent/checks.py`. The app itself calculates nothing.

### The checks (`agent/checks.py`)

Based on the "five pillars" of data observability (freshness, volume, schema, distribution, lineage) and standard dbt tests. Every limit was set from the healthy data, which passes all 8 with a wide margin.

| Check | Fails when | Demo |
| --- | --- | --- |
| Schema | a contract column is missing | ❌ on schema break |
| Volume | today's orders are >30% below **or above** expected | ❌ on partial load (−78%) |
| Freshness | the latest order is >15 min before 07:00 | ❌ on partial load (last order 00:47, 6 h late) |
| Unique order_id | any order_id appears twice | – |
| Column types | a column's type differs from the contract | – |
| No empty values | any empty value in today's rows | – |
| Valid values | an amount ≤ 0 or a channel other than store/online | – |
| Average basket | today's average order is outside 0.5×–2× the usual for that slot | – |

Tested with simulated failures (not demo buttons): a retry that loads the same rows twice → Volume + Unique; prices in cents → Basket (×118); 2% empty cust_id → No empty values; a new channel "app" → Valid values; feed stopped at 06:30 → Freshness only (volume was just −11%, under the limit). Those go to the agent as scenario "other" or "duplicate_load": offline that's the safe fallback (cause "Unknown", ask a human), online Claude diagnoses them. The two demo scenarios behave exactly as before. The runner also sends the failed checks to the agent as `failed_checks` (an addition to the contract.md facts).

### Known limits

- Only the two demo failures have buttons and saved offline answers. `data/status.py` (Quentin's) still only checks volume (too low) and columns.
- Only the `orders` table is checked, with fixed limits. Q&A answer: in production the same checks run on every table with baselines learned from history (Monte Carlo), and the hold, alert and approval work the same for any failure.
- If the agent is switched off while an alert is still open (or the app is restarted, which switches it off), the checklist goes grey next to the open alert. Just click Reset between runs.
- After changing anything in `agent/` or `data/`, fully restart the app (Ctrl+C, then `streamlit run app/app.py`). A browser refresh only reloads `app.py`.
- The repo lives in OneDrive on my laptop and works fine. If you see a "file is locked" error, pause OneDrive sync or move the repo out of OneDrive.
- Bugs in the app or runner → Shusei.
