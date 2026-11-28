# Contract

The agreements every part of the project builds on. Change this file only after telling the whole team.

## 1. Files and locations

| What | Where | Owner |
| --- | --- | --- |
| Database | `data/rivelle.duckdb` | Quentin |
| Failure and reset scripts | `data/break_partial_load.py`, `data/break_schema.py`, `data/reset.py` | Quentin |
| Agent | `agent/agent.py`, function `diagnose(facts)` | Ketan |
| Saved agent answers (offline mode) | `agent/samples/partial_load.json`, `agent/samples/schema_change.json` | Ketan |
| Checks, dependency map, runner | `agent/checks.py`, `agent/dependencies.py`, `agent/runner.py` | Shusei |
| Action log | `action_log.json` | Shusei |
| Demo app | `app/app.py` | Shusei |

The API key lives in `.env` (never committed). Set `OFFLINE=1` in `.env` to replay the saved answers instead of calling the API.

## 2. The `orders` table

| Column | Type | Example |
| --- | --- | --- |
| `order_id` | INTEGER | 100234 |
| `cust_id` | INTEGER | 5821 |
| `order_time` | TIMESTAMP | 2026-11-27 06:42:10 |
| `amount_eur` | DOUBLE | 89.90 |
| `channel` | VARCHAR, `store` or `online` | online |

`break_schema.py` renames `cust_id` to `customer_id`. Everything else expects `cust_id`.

## 3. What the runner sends to the agent: `diagnose(facts)`

```python
facts = {
    "scenario": "partial_load",          # or "schema_change" (used to pick the offline sample)
    "table": "orders",
    "row_count": 12000,                  # rows found
    "expected_row_count": 55000,         # baseline for this weekday and time
    "missing_or_renamed_column": None,   # or {"expected": "cust_id", "found_instead": "customer_id"}
    "extract_log": "e-commerce extract finished with status TIMEOUT after 300s",  # optional
    "affected_tables": ["clean_orders", "daily_revenue", "dashboard", "demand_forecast"],
}
```

## 4. What the agent sends back

A Python dict with exactly these five keys:

```python
{
    "cause": "The e-commerce extract timed out, so only 12,000 of about 55,000 orders loaded.",
    "impact": ["clean_orders", "daily_revenue", "dashboard", "demand_forecast"],
    "action": "rerun",                   # "rerun" or "request_approval"
    "evidence": "high",                  # "high" or "needs review"
    "explanation": "Today's online orders are incomplete because the data extract stopped early. Rerunning it should restore them."
}
```

- `cause`: the most likely root cause, one sentence.
- `impact`: downstream tables, dashboards and models affected.
- `action`: `rerun` only if the cause is clear and rerunning is safe; otherwise `request_approval`.
- `evidence`: `high` only if the facts directly prove the cause.
- `explanation`: two sentences a business user can understand (shown on the alert card).

If anything goes wrong (no network, bad answer), the agent returns `action: "request_approval"` with `cause: "Unknown"`. The runner treats that like any other approval request.

## 5. Actions

Only these three actions exist. Nothing else may ever run.

| Action | Who triggers it | When | What it does |
| --- | --- | --- | --- |
| `hold` | Runner, automatically | As soon as a check fails, before the agent is called | Freezes the dashboard on "On hold: data incomplete" so no wrong number is shown |
| `rerun` | Agent decides, runner executes | The agent returns `action: "rerun"` | Reloads the data (`reset.py` in the demo), reruns the check, and releases the hold if it passes |
| `request_approval` | Agent decides, runner executes | The agent returns `action: "request_approval"` | Shows the Approve button; the fix runs only after a human clicks it |

Every action is appended to `action_log.json` as:

```python
{"time": "07:02", "action": "hold", "by": "runner", "reason": "orders 78% below baseline"}
```
