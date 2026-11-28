"""The runner: checks the data, holds the dashboard, asks the agent, does what it says.

    from agent import runner
    runner.monitor(offline=True)   # one monitoring pass (the app calls this on every refresh)
    runner.approve()               # the human clicked Approve
    runner.demo_reset()            # clean slate: healthy data, no hold, empty log

Also works from the command line:
    python -m agent.runner          # one monitoring pass, prints the log
    python -m agent.runner approve

State lives in two files at the repo root (both git-ignored), so the app and the command
line see the same thing:
    agent_state.json  - is the dashboard on hold, the open incident, when the break happened
    action_log.json   - every step, in the contract.md format plus elapsed seconds

Only the three contract actions ever change anything: hold, rerun, request_approval.
The other log entries (detect, diagnose, approve, release) record what happened.
"""

import json
import subprocess
import sys
import time
from datetime import timedelta
from pathlib import Path

from agent.agent import diagnose
from agent.checks import run_checks, summary
from agent.dependencies import downstream
from data.db import NOW, REPO_DIR

STATE_PATH = REPO_DIR / "agent_state.json"
LOG_PATH = REPO_DIR / "action_log.json"
DATA_DIR = REPO_DIR / "data"

EMPTY_STATE = {
    "hold": False,          # True = dashboard shows "On hold: ..." instead of the figure
    "incident": None,       # the open or last incident: check result, facts, answer, status
    "break_started": None,  # wall-clock time of the last Break click (for the demo clock)
    "wrong_shown": False,   # did the dashboard show a wrong or broken figure since that Break?
}


# ---------- state and log files ----------

def _read_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def _write_json(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
    tmp.replace(path)


def load_state():
    return {**EMPTY_STATE, **_read_json(STATE_PATH, {})}


def save_state(state):
    _write_json(STATE_PATH, state)


def read_log():
    return _read_json(LOG_PATH, [])


# Optional hooks set by the app: called after every log entry, and a pause so the panel can follow.
_on_step = None
_pause_s = 0.0


def log(action, by, reason, state=None):
    """Appends one step: {"time": "07:00:02", "action": ..., "by": ..., "reason": ..., "elapsed_s": 2.1}.

    "time" is the demo clock: 07:00 on Black Friday plus the real seconds since Break was clicked.
    "elapsed_s" is the same number of seconds, so Jo can read the timings straight from the log.
    """
    state = state or load_state()
    started = state.get("break_started")
    elapsed = round(time.time() - started, 1) if started else 0.0
    entry = {
        "time": (NOW + timedelta(seconds=elapsed)).strftime("%H:%M:%S"),
        "action": action,
        "by": by,
        "reason": reason,
        "elapsed_s": elapsed,
    }
    entries = read_log()
    entries.append(entry)
    _write_json(LOG_PATH, entries)
    if _on_step:
        _on_step(entry)
    if _pause_s:
        time.sleep(_pause_s)
    return entry


# ---------- the scripts (run as separate processes, exactly like `python <file>`) ----------

def run_script(name):
    """Runs data/<name>. The app must not hold a DuckDB connection while this runs."""
    result = subprocess.run(
        [sys.executable, str(DATA_DIR / name)],
        cwd=REPO_DIR, capture_output=True, text=True, timeout=60,
    )
    if result.returncode != 0:
        raise RuntimeError(f"{name} failed: {(result.stderr or result.stdout).strip()[-500:]}")
    return result.stdout.strip()


def break_data(kind):
    """Demo buttons. kind = 'partial_load' or 'schema_change'. Starts the demo clock."""
    script = {"partial_load": "break_partial_load.py", "schema_change": "break_schema.py"}[kind]
    state = load_state()
    incident = state["incident"]
    if not (incident and incident["status"] in ("open", "awaiting_approval")):
        state["break_started"] = time.time()  # new incident: restart the demo clock at 07:00:00
        state["wrong_shown"] = False
        state["incident"] = None  # the old incident is over; any incident from now on belongs to this break
        save_state(state)
    return run_script(script)


def demo_reset():
    """Reset button: healthy data, no hold, no incident, empty log."""
    output = run_script("reset.py")
    save_state(dict(EMPTY_STATE))
    _write_json(LOG_PATH, [])
    return output


def mark_wrong_shown():
    """The app calls this when it puts a wrong or broken figure on screen (for the results strip)."""
    state = load_state()
    if not state["wrong_shown"]:
        state["wrong_shown"] = True
        save_state(state)


# ---------- monitoring ----------

def build_facts(check):
    """The diagnose() input, in the contract.md section 3 format."""
    renamed = None
    if check["missing_columns"]:
        renamed = {
            "expected": check["missing_columns"][0],
            "found_instead": check["unexpected_columns"][0] if check["unexpected_columns"] else None,
        }
    problems = check["problems"]
    # The scenario picks the saved offline answer. Only the two demo scenarios have one; anything
    # else gets the agent's safe fallback offline ("Unknown", ask a human) and a real diagnosis online.
    if renamed:
        scenario = "schema_change"
    elif "volume" in problems:
        scenario = "partial_load"
    elif "volume_high" in problems or "unique" in problems:
        scenario = "duplicate_load"
    else:
        scenario = "other"
    return {
        "scenario": scenario,
        "table": "orders",
        "row_count": check["row_count"],
        "expected_row_count": check["expected_row_count"],
        "missing_or_renamed_column": renamed,
        "extract_log": check["extract_log"],
        "affected_tables": downstream("orders"),
        # extra evidence for the agent (an addition to contract.md section 3; the agent reads it as text)
        "failed_checks": [c["detail"] for c in check.get("checks", []) if c["ok"] is False],
    }


def _fix_and_verify(state, by):
    """Reruns the load (reset.py in the demo), checks again, releases the hold if it passes."""
    run_script("reset.py")
    check = run_checks()
    incident = state["incident"]
    if check["ok"]:
        state["hold"] = False
        incident["status"] = "resolved"
        save_state(state)
        log("release", "runner", "checks pass again: " + summary(check) + "; dashboard released", state)
    else:
        # The fix didn't work: keep the hold and hand it to a human.
        incident["status"] = "awaiting_approval"
        save_state(state)
        log("request_approval", "runner", f"fix by {by} did not pass the checks: {summary(check)}", state)
    return state


def set_hooks(on_step=None, pause_s=0.0):
    """The app passes a callback to show each step live, and a pause (seconds) between steps."""
    global _on_step, _pause_s
    _on_step, _pause_s = on_step, pause_s


def monitor(offline=None):
    """One monitoring pass. Does nothing if the data is healthy or an incident is already open."""
    state = load_state()
    incident = state["incident"]
    if incident and incident["status"] in ("open", "awaiting_approval"):
        return state  # already handled; waiting for the fix or for Approve

    check = run_checks()
    if check["ok"]:
        return state

    # 1. Detect and hold, before the agent is even called, so no wrong number can be shown.
    reason = summary(check)
    state["hold"] = True
    state["incident"] = {"status": "open", "check": check, "facts": None, "answer": None,
                         "break_started": state["break_started"]}
    save_state(state)
    log("detect", "checks", reason, state)
    log("hold", "runner", reason + "; dashboard frozen", state)

    # 2. Ask the agent.
    facts = build_facts(check)
    answer = diagnose(facts, offline=offline)
    state["incident"].update(facts=facts, answer=answer)
    save_state(state)
    log("diagnose", "agent", f"{answer['cause']} (evidence: {answer['evidence']})", state)

    # 3. Do what it says. Only rerun with high evidence; anything else waits for a human.
    if answer["action"] == "rerun" and answer["evidence"] == "high":
        log("rerun", "agent", "high evidence that a rerun is safe; rerunning the extract", state)
        return _fix_and_verify(state, by="agent")

    state["incident"]["status"] = "awaiting_approval"
    save_state(state)
    log("request_approval", "agent", "not safe to fix automatically; waiting for a human", state)
    return state


def approve(by="human"):
    """The Approve button: run the proposed fix, then verify."""
    state = load_state()
    incident = state["incident"]
    if not incident or incident["status"] != "awaiting_approval":
        return state
    log("approve", by, "fix approved on the dashboard", state)
    return _fix_and_verify(state, by=by)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "approve":
        approve()
    else:
        monitor()
    print(json.dumps(read_log(), indent=2))
