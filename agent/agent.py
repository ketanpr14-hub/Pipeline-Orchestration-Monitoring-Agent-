"""Rivelle monitoring agent: turns the facts of a data incident into a diagnosis.

Usage from other files (Shusei's runner):
    from agent.agent import diagnose
    answer = diagnose(facts)   # returns a dict in the contract.md format

Set OFFLINE=1 to replay the saved sample answers instead of calling the API.
"""

import json
import os
from pathlib import Path

from anthropic import Anthropic
from dotenv import load_dotenv

load_dotenv()  # reads ANTHROPIC_API_KEY from the .env file (which is listed in .gitignore)

MODEL = "claude-sonnet-5-5"  # cheaper than Opus and plenty for this task
ALLOWED_ACTIONS = {"rerun", "request_approval"}
REQUIRED_KEYS = {"cause", "impact", "action", "evidence", "explanation"}
SAMPLES_DIR = Path(__file__).parent / "samples"

# The contract.md answer format, written as a tool schema.
# Forcing Claude to "call" this tool guarantees we get back valid, structured JSON.
REPORT_TOOL = {
    "name": "report_diagnosis",
    "description": "Report the diagnosis of a data pipeline incident.",
    "input_schema": {
        "type": "object",
        "properties": {
            "cause": {"type": "string", "description": "Most likely root cause, one sentence."},
            "impact": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Downstream tables, dashboards and models affected.",
            },
            "action": {
                "type": "string",
                "enum": ["rerun", "request_approval"],
                "description": "rerun only if the cause is clear and rerunning is safe; otherwise request_approval.",
            },
            "evidence": {
                "type": "string",
                "enum": ["high", "needs review"],
                "description": "high only if the facts directly prove the cause.",
            },
            "explanation": {
                "type": "string",
                "description": "Two sentences a business user can understand.",
            },
        },
        "required": ["cause", "impact", "action", "evidence", "explanation"],
    },
}

SYSTEM_PROMPT = """You are a data pipeline monitoring agent for Rivelle, a retailer.
You receive the facts of a failed data check. Diagnose the cause, list the affected
assets, and choose an action. Only choose "rerun" when the facts clearly show an
incomplete load that a rerun will fix. For anything ambiguous, such as a renamed or
missing column, choose "request_approval" so a human decides.

Always give your answer by calling the report_diagnosis tool, exactly once,
and write nothing else."""

_client = None


def _get_client():
    global _client
    if _client is None:
        _client = Anthropic()  # picks up ANTHROPIC_API_KEY from the environment
    return _client


def _safe_fallback(reason):
    """Answer used if anything goes wrong: never act on our own, ask a human."""
    return {
        "cause": "Unknown",
        "impact": [],
        "action": "request_approval",
        "evidence": "needs review",
        "explanation": f"The agent could not complete its diagnosis ({reason}). A human should review.",
    }


def diagnose(facts, offline=None):
    """Takes the facts of an incident and returns an answer in the contract.md format.

    Args:
        facts: dict, e.g.
            {"scenario": "partial_load", "table": "orders",
             "row_count": 12000, "expected_row_count": 55000,
             "missing_or_renamed_column": None,
             "affected_tables": ["clean_orders", "daily_revenue", "dashboard", "demand_forecast"]}
        offline: True to replay agent/samples/<scenario>.json. Defaults to the OFFLINE env var.

    Returns:
        dict with keys cause, impact, action, evidence, explanation.
    """
    if offline is None:
        offline = os.environ.get("OFFLINE") == "1"

    if offline:
        sample = SAMPLES_DIR / f"{facts.get('scenario', 'partial_load')}.json"
        if sample.exists():
            return json.loads(sample.read_text())
        return _safe_fallback(f"no saved sample {sample.name}")

    try:
        response = _get_client().messages.create(
            model=MODEL,
            max_tokens=1024,
            system=SYSTEM_PROMPT,
            tools=[REPORT_TOOL],
            # Forcing a specific tool isn't supported on this model, so we let Claude choose
            # ("auto") and tell it in the system prompt to always answer with this tool.
            tool_choice={"type": "auto"},
            messages=[{"role": "user", "content": "Incident facts:\n" + json.dumps(facts, indent=2)}],
        )
    except Exception as error:  # network down, bad key, no credits...
        print(f"[agent] API call failed: {type(error).__name__}: {error}")
        return _safe_fallback(f"{type(error).__name__}: {error}")

    answer = None
    for block in response.content:
        if block.type == "tool_use" and block.name == "report_diagnosis":
            answer = dict(block.input)
            break

    if answer is None:
        # Backup: Claude answered in plain text instead of calling the tool; try to read JSON from it.
        text = "".join(block.text for block in response.content if block.type == "text")
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end > start:
            try:
                answer = json.loads(text[start : end + 1])
            except json.JSONDecodeError:
                pass

    if not isinstance(answer, dict) or not REQUIRED_KEYS.issubset(answer):
        return _safe_fallback("no structured answer returned")

    if answer.get("action") not in ALLOWED_ACTIONS:  # safety net: never run an unknown action
        answer["action"] = "request_approval"
        answer["evidence"] = "needs review"
    return answer


def save_sample(facts):
    """Calls the API once and saves the answer as agent/samples/<scenario>.json for offline mode."""
    answer = diagnose(facts, offline=False)
    if answer["cause"] == "Unknown":  # the API call failed: don't overwrite samples with the fallback
        return None, answer
    SAMPLES_DIR.mkdir(exist_ok=True)
    path = SAMPLES_DIR / f"{facts['scenario']}.json"
    path.write_text(json.dumps(answer, indent=2))
    return path, answer


TEST_FACTS = [
    {
        "scenario": "partial_load",
        "table": "orders",
        "row_count": 12000,
        "expected_row_count": 55000,
        "missing_or_renamed_column": None,
        "extract_log": "e-commerce extract finished with status TIMEOUT after 300s",
        "affected_tables": ["clean_orders", "daily_revenue", "dashboard", "demand_forecast"],
    },
    {
        "scenario": "schema_change",
        "table": "orders",
        "row_count": 55000,
        "expected_row_count": 55000,
        "missing_or_renamed_column": {"expected": "cust_id", "found_instead": "customer_id"},
        "affected_tables": ["clean_orders", "daily_revenue", "dashboard", "demand_forecast"],
    },
]


if __name__ == "__main__":
    # Runs only when you do `python -m agent.agent`, never when another file imports diagnose.
    for facts in TEST_FACTS:
        path, answer = save_sample(facts)
        print(f"--- {facts['scenario']} -> " + (f"saved to {path}" if path else "NOT saved (API call failed)"))
        print(json.dumps(answer, indent=2))