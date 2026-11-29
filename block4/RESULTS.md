# Block 4 results: test, measure, backup video

Date: 29 Nov 2026 | Platform: MacBook Air (macOS), Chrome, Python venv, Streamlit

## 1. Summary

- Both demo scenarios were run end to end: **10 runs of partial load and 10 runs of schema change**. **No bugs found**, nothing took more than 5 seconds.
- **Offline test (Wi-Fi off): 5 runs, no problems.**
- The 3 slide numbers come from the 10 partial-load runs (section 3).
- Live Claude API mode was **not tested** (no API key). All results are in Offline mode.
- Backup video recorded (shared separately in the group chat). Screenshots are in `block4/screenshots/`.

## 2. Test conditions

| Setting | Value |
|---|---|
| Mode | Offline (saved agent answers from `agent/samples/`) |
| Pause between agent steps | 0 s (raw speed) |
| Database | Local DuckDB, reset with the Reset button (`python data/reset.py`) before every run |
| Demo clock | Fri 27 Nov 2026 07:00 (Black Friday) |
| Timing source | Results strip in the app (measured from the Break click) |
| Agent | ON for all measured runs; Reset between runs |

## 3. The 3 numbers (partial load, 10 runs)

| Metric | Without agent | With agent |
|---|---|---|
| Wrong sales figures shown to the business | **1** | **0** (10 of 10 runs) |
| Seconds from break to alert | not caught | **0.32 s** average (median 0.3, range 0.3-0.4) |
| Seconds from break to correct figure back | still wrong | **1.14 s** average (median 1.1, range 1.1-1.3) |

Without the agent the dashboard shows **EUR 1,026,556** from 12,000 orders, which is **78% below** the expected ~54,962 orders. The healthy figure is **EUR 4,734,506** from 55,128 orders. With the agent ON, the dashboard goes straight from the correct figure to "On hold" and back to the correct figure, so no wrong figure is ever shown.

Use **78%** everywhere (the team plan's 70% is outdated).

### Raw runs, partial load, agent ON (n = 10)

| Run | Wrong figures | Break to alert (s) | Break to correct figure (s) |
|---|---|---|---|
| 1 | 0 | 0.4 | 1.3 |
| 2 | 0 | 0.3 | 1.1 |
| 3 | 0 | 0.3 | 1.1 |
| 4 | 0 | 0.4 | 1.2 |
| 5 | 0 | 0.3 | 1.1 |
| 6 | 0 | 0.3 | 1.2 |
| 7 | 0 | 0.3 | 1.1 |
| 8 | 0 | 0.3 | 1.1 |
| 9 | 0 | 0.3 | 1.1 |
| 10 | 0 | 0.3 | 1.1 |
| **Mean** | **0** | **0.32** | **1.14** |

Run 1 was slightly slower (0.4 s / 1.3 s), probably a first-run warm-up. The other runs were within 0.1 s of each other because everything is local and deterministic in Offline mode.

## 4. Schema change (human in the loop, 10 runs)

- Scenario: `orders.cust_id` renamed to `customer_id`; the extract still reports SUCCESS.
- All 10 runs passed. With the agent ON the dashboard goes **On hold: data structure changed** in about **0.3 s**; wrong figures shown = **0**.
- Alert: "column cust_id missing (found customer_id)", proposed action `request_approval`, evidence `high`. The dashboard stays on hold until a human clicks **Approve fix**.
- After Approve fix the correct figure (EUR 4,734,506) returns and the alert shows as resolved.
- Break to correct figure was about 3.4 s, but this **includes the time a human takes to click Approve**, so it is not a system speed and **should not be used on slide 3**. Use this scenario to show the human-approval step, not speed.

## 5. Offline test (Wi-Fi off)

- 5 runs with Wi-Fi switched off and Offline mode ON: no problems, same behaviour as with Wi-Fi.

## 6. Checks run after every load (agent ON, healthy data)

8 passed, 0 failed: schema, volume vs expected (55,128 vs ~54,962, +0%), freshness (latest order 06:59:59), unique order_id, column types, no empty values, valid values, average basket (EUR 85.88 vs usual EUR 72.52).

## 7. Bugs found

None. No issue needed to be sent to Quentin (data), Shusei (app/runner) or Ketan (agent answers).

## 8. Limits and notes for the slides

- **Offline mode only.** Times exclude real Claude API latency; a live call would add a few seconds. Say "in offline demo mode" next to the numbers.
- **On stage the demo uses a 1 s pause per step**, so the app shows larger values than slide 3 (for example about 1.4 s to alert and 5.3 s to recovery in a trial run). Either explain that the demo is deliberately slowed down, or say "under 2 seconds" on the slide.
- The healthy extract takes 281 s against a 300 s timeout by design (Quentin's note).
- Reset the app between every run; restart Streamlit after changing anything in `agent/` or `data/`.

## 9. Files for Elvira

`block4/screenshots/`:

- `dashboard_before.png`: agent OFF after partial load, wrong figure EUR 1,026,556 (-78%), "Wrong numbers: 1"
- `dashboard_after.png`: agent ON, figure back to EUR 4,734,506, 0 wrong numbers, 0.3 s and 1.1 s, 8 checks passed
- `alert_card.png`: agent alert (cause, impact, action, evidence) and the action log hold, diagnose, rerun, release

## 10. Ready-to-use line for slide 3

Without the agent, 1 wrong figure reached the business: EUR 1.03M instead of EUR 4.73M, 78% too low. With the agent, 0 wrong figures: the problem was caught in about 0.3 s and the correct figure restored in about 1.1 s, automatically (10 runs, offline demo mode). For schema changes the agent holds the dashboard and waits for a human to approve.