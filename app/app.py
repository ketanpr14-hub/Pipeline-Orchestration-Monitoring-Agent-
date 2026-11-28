"""Rivelle demo screen: the Black Friday dashboard, the break buttons and the agent.

    streamlit run app/app.py

Layout (wide, light, large text for the projector):
  header bar           Rivelle brand, demo clock, agent ON/OFF pill
  controls             agent switch, Break: partial load, Break: schema change, Reset
  results strip        wrong figures shown / detected in / correct figure back in (measured live)
  pipeline             extract -> orders -> clean_orders -> daily_revenue -> dashboard + demand_forecast
  two columns          left: sales figure (or On hold) + orders vs. expected chart
                       right: monitoring agent (checks, live steps, alert, timeline)
  sidebar (collapsed)  offline mode and demo settings, out of the audience's sight

Rules from HANDOFF.md that this file follows:
  * no DuckDB connection is kept open: every read opens, queries and closes;
  * the clock is data.db.NOW (Fri 27 Nov 2026 07:00), never datetime.now();
  * the baseline comes from data.status.EXPECTED_SQL (with the Black Friday uplift).
"""

import html
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # repo root, so `agent` and `data` import

import altair as alt  # noqa: E402
import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

from agent import runner  # noqa: E402
from agent.checks import hourly_orders, run_checks, short_problem, summary  # noqa: E402
from data.db import DB_PATH, NOW, TODAY, connect  # noqa: E402

load_dotenv()

st.set_page_config(page_title="Rivelle · Black Friday sales", page_icon="📈",
                   layout="wide", initial_sidebar_state="collapsed")

GREEN, RED, AMBER, BLUE, GREY, NAVY = "#2e7d32", "#c62828", "#ef6c00", "#1d4ed8", "#6b7280", "#1f2a44"

st.html(f"""
<style>
  .block-container {{padding-top: 3.2rem; padding-bottom: 2rem; max-width: 1500px;}}
  .topbar {{display:flex; align-items:center; justify-content:space-between; gap:1rem; flex-wrap:wrap;
            background:{NAVY}; color:#fff; border-radius:14px; padding:0.8rem 1.3rem; margin-bottom:0.6rem;}}
  .brand {{display:flex; align-items:center; gap:0.7rem; font-size:1.6rem; font-weight:700;}}
  .logo {{background:#fff; color:{NAVY}; border-radius:10px; width:2.3rem; height:2.3rem; display:flex;
          align-items:center; justify-content:center; font-weight:800;}}
  .brand .sub {{font-weight:400; opacity:0.75; font-size:1.15rem;}}
  .clock {{font-size:1.15rem; opacity:0.9;}}
  .pill {{border-radius:999px; padding:0.3rem 0.9rem; font-weight:700; font-size:1rem; white-space:nowrap;}}
  .pill-on {{background:#dcfce7; color:{GREEN};}}
  .pill-off {{background:#e5e7eb; color:#374151;}}

  .tiles {{display:grid; grid-template-columns:repeat(3, 1fr); gap:0.8rem; margin:0.4rem 0 0.8rem;}}
  .tile {{background:#fff; border:1px solid #e5e7eb; border-radius:12px; padding:0.7rem 1rem;}}
  .tile .label {{color:{GREY}; font-size:0.95rem;}}
  .tile .value {{font-size:2rem; font-weight:800; line-height:1.2;}}
  .tile .note {{color:{GREY}; font-size:0.85rem;}}

  .col-title {{font-size:1.35rem; font-weight:800; color:#111827; margin:0.6rem 0 0.2rem;}}
  .section {{color:{GREY}; font-size:0.9rem; font-weight:700; text-transform:uppercase; letter-spacing:0.06em;
             margin:0.4rem 0 0.3rem;}}
  .pipe {{display:flex; align-items:center; gap:0.4rem; flex-wrap:wrap; background:#f8fafc;
          border:1px solid #e5e7eb; border-radius:12px; padding:0.8rem;}}
  .node {{border-radius:10px; padding:0.45rem 0.8rem; min-width:9.5rem; border:2px solid; background:#fff;}}
  .node .name {{font-weight:700; font-family:ui-monospace, Menlo, Consolas, monospace; font-size:0.95rem;}}
  .node .state {{font-size:0.82rem;}}
  .ok   {{border-color:{GREEN}; color:{GREEN};}}
  .bad  {{border-color:{RED}; color:{RED}; background:#fdecea;}}
  .held {{border-color:{AMBER}; color:{AMBER}; background:#fff4e5;}}
  .arrow {{color:#9ca3af; font-size:1.4rem;}}
  .fork {{display:flex; flex-direction:column; gap:0.4rem;}}
  .pipe-note {{color:{GREY}; font-size:0.9rem; margin-top:0.3rem;}}

  .fig-label {{color:{GREY}; font-size:1.05rem;}}
  .big-figure {{font-size:4.4rem; font-weight:800; line-height:1.05; margin:0.2rem 0; color:#111827;}}
  .fig-sub {{font-size:1.2rem;}}
  .neg {{color:{RED}; font-weight:700;}}
  .hold-box {{background:#fff4e5; border:3px solid {AMBER}; border-radius:12px; padding:1.1rem 1.4rem;
              font-size:2.3rem; font-weight:800; color:#e65100; margin:0.3rem 0;}}
  .err-box {{background:#fdecea; border:3px solid {RED}; border-radius:12px; padding:1.1rem 1.4rem;
             font-size:1.35rem; color:#b71c1c; margin:0.3rem 0;}}

  .slack {{background:#fff; border:1px solid #e5e7eb; border-left:6px solid {RED}; border-radius:12px;
           padding:0.9rem 1.1rem; font-size:1.02rem;}}
  .slack.resolved {{border-left-color:{GREEN};}}
  .slack-head {{display:flex; align-items:center; gap:0.5rem; flex-wrap:wrap; margin-bottom:0.4rem;}}
  .avatar {{background:{NAVY}; color:#fff; border-radius:8px; width:2rem; height:2rem; display:flex;
            align-items:center; justify-content:center;}}
  .app-tag {{background:#e5e7eb; color:#374151; border-radius:4px; font-size:0.7rem; padding:0 0.3rem; font-weight:700;}}
  .muted {{color:{GREY}; font-size:0.9rem;}}
  .headline {{font-size:1.2rem; font-weight:700; margin:0.2rem 0 0.5rem;}}
  .slack p {{margin:0.25rem 0;}}
  .chip {{display:inline-block; background:#f1f5f9; border:1px solid #e2e8f0; border-radius:6px;
          padding:0 0.4rem; margin:0 0.2rem 0.2rem 0; font-family:ui-monospace, Menlo, Consolas, monospace;
          font-size:0.88rem;}}
  .quote {{border-left:4px solid #cbd5e1; padding:0.3rem 0.8rem; color:#334155; margin:0.5rem 0; background:#f8fafc;}}
  .footer-ok {{color:{GREEN}; font-weight:700; margin-top:0.4rem;}}
  .footer-wait {{color:{AMBER}; font-weight:700; margin-top:0.4rem;}}

  .tl {{display:flex; flex-direction:column; gap:0.35rem; max-height:22rem; overflow-y:auto;}}
  .tl-row {{display:grid; grid-template-columns:1.6rem 5.2rem 9.5rem 4.5rem 1fr; gap:0.4rem; align-items:start;
            background:#fff; border:1px solid #eef0f3; border-radius:8px; padding:0.35rem 0.6rem; font-size:0.95rem;}}
  .tl-time {{font-family:ui-monospace, Menlo, Consolas, monospace; color:#374151;}}
  .tl-act {{border-radius:999px; padding:0 0.5rem; font-weight:700; font-size:0.85rem; text-align:center;
            background:#e5e7eb; color:#374151;}}
  .act-detect, .act-diagnose {{background:#dbeafe; color:{BLUE};}}
  .act-hold, .act-request_approval {{background:#ffedd5; color:#c2410c;}}
  .act-rerun, .act-approve, .act-release {{background:#dcfce7; color:{GREEN};}}
  .tl-by {{color:{GREY};}}

  .checks {{display:grid; grid-template-columns:1fr 1fr; gap:0.3rem 0.8rem; background:#fff;
             border:1px solid #e5e7eb; border-radius:12px; padding:0.6rem 0.8rem; margin-bottom:0.6rem;}}
  .chk {{display:grid; grid-template-columns:1.4rem 1fr; gap:0.2rem; font-size:0.92rem; line-height:1.3;}}
  .chk .d {{color:{GREY}; font-size:0.8rem;}}
  .chk.fail {{color:{RED}; font-weight:700;}}
  .chk.fail .d {{color:{RED}; font-weight:400;}}
  .chk.off {{color:#9ca3af;}}
  .checks-note {{grid-column:1 / -1; color:{GREY}; font-size:0.85rem;}}
</style>
""")

ICONS = {"detect": "🔎", "hold": "⏸️", "diagnose": "🧠", "rerun": "🔁",
         "request_approval": "🙋", "approve": "✅", "release": "▶️"}
OPEN = ("open", "awaiting_approval")

# ---------- session defaults ----------
if "agent_on" not in st.session_state:
    st.session_state.agent_on = False  # start with the agent off: the "before" half of the demo
if "offline" not in st.session_state:
    st.session_state.offline = os.environ.get("OFFLINE") == "1" or not os.environ.get("ANTHROPIC_API_KEY")
if "pause_s" not in st.session_state:
    st.session_state.pause_s = 1.0
if not DB_PATH.exists():
    runner.demo_reset()


def esc(text):
    return html.escape(str(text))


# ---------- button callbacks (run before the page is drawn) ----------
def _safe(fn, *args):
    try:
        st.session_state.message = ("ok", fn(*args))
    except Exception as error:  # show it on the page instead of crashing the demo
        st.session_state.message = ("error", str(error))


def on_break_partial():
    _safe(runner.break_data, "partial_load")


def on_break_schema():
    _safe(runner.break_data, "schema_change")


def on_reset():
    _safe(runner.demo_reset)


def on_approve():
    st.session_state.do_approve = True  # handled below, so the steps show live on the page


# ---------- data reads (each opens and closes its own connection) ----------
def read_dashboard():
    """Returns (figure, orders, None) or (None, None, error_line) when the view is broken."""
    try:
        with connect(read_only=True) as con:
            figure, orders = con.execute("SELECT online_sales_eur, online_orders FROM dashboard").fetchone()
        return figure, orders, None
    except Exception as error:  # the schema break makes the dashboard view unreadable
        return None, None, str(error).splitlines()[0]


def read_hourly():
    """Hourly orders vs. expected, calculated by the monitoring code (agent/checks.py); the app only draws it."""
    rows = hourly_orders()
    return pd.DataFrame({
        "time": [r["time"] for r in rows],
        "Expected (baseline)": [r["expected"] for r in rows],
        "Actual": [r["actual"] for r in rows],
    })


# ---------- pieces of the page ----------
def render_header():
    on = st.session_state.agent_on
    pill = '<span class="pill pill-on">🤖 Monitoring agent ON</span>' if on else \
        '<span class="pill pill-off">Monitoring agent OFF</span>'
    st.html(f"""
    <div class="topbar">
      <div class="brand"><span class="logo">R</span>Rivelle <span class="sub">Sales data monitoring</span></div>
      <div class="clock">🛍️ Black Friday · {NOW:%a %d %b %Y} · {NOW:%H:%M}</div>
      {pill}
    </div>""")


def pipeline_html(state, check):
    """Each box: green ok, red where the problem is, amber held. Without the agent, nobody is
    watching, so the scheduler shows every job as a success (that is the problem)."""
    incident = state["incident"]
    agent_on = st.session_state.agent_on
    names = ["ecommerce_extract", "orders", "clean_orders", "daily_revenue", "dashboard", "demand_forecast"]
    look = {n: ("ok", "✓ success") for n in names}
    note = "Scheduler view: every job reported success." if not agent_on else \
        "Monitored by the agent: volume and schema checked after every load."

    if state["hold"] and incident and incident["status"] in OPEN:
        c = incident["check"]
        for n in names[2:]:
            look[n] = ("held", "⏸ held")
        look["orders"] = ("bad", "✗ " + (short_problem(c) or "check failed"))
        if c.get("extract_log") and "TIMEOUT" in c["extract_log"]:
            look["ecommerce_extract"] = ("bad", "✗ TIMEOUT after 300 s")
        note = "The agent traced the problem upstream and held everything downstream, so no wrong number is published."
    elif agent_on and check["ok"]:
        look = {n: ("ok", "✓ checked") for n in names}

    def node(n):
        cls, label = look[n]
        return f'<div class="node {cls}"><div class="name">{n}</div><div class="state">{esc(label)}</div></div>'

    arrow = '<span class="arrow">→</span>'
    chain = arrow.join(node(n) for n in names[:4])
    fork = f'<div class="fork">{node("dashboard")}{node("demand_forecast")}</div>'
    return f'<div class="pipe">{chain}{arrow}{fork}</div><div class="pipe-note">{esc(note)}</div>'


def hold_reason(state):
    """The hold headline, matched to what the check found."""
    incident = state["incident"] or {}
    problems = (incident.get("check") or {}).get("problems", [])
    headlines = {  # most important first, same order as agent/checks.py
        "schema": "data structure changed",
        "volume": "data incomplete",
        "freshness": "data is late",
        "unique": "duplicate orders",
        "volume_high": "unusual data volume",
        "types": "data structure changed",
        "not_null": "data has empty values",
        "values": "invalid values in the data",
        "basket": "unusual order values",
    }
    return next((headlines[p] for p in problems if p in headlines), "data check failed")


def checks_html(check):
    """The checklist on the engineer side. Without the agent nobody runs these checks."""
    agent_on = st.session_state.agent_on
    rows = []
    for c in check["checks"]:
        if not agent_on:
            icon, cls, detail = "–", "off", "not checked"
        elif c["ok"] is None:
            icon, cls, detail = "–", "off", c["detail"]
        elif c["ok"]:
            icon, cls, detail = "✅", "", c["detail"]
        else:
            icon, cls, detail = "❌", "fail", c["detail"]
        rows.append(f'<div class="chk {cls}"><span>{icon}</span><div>{esc(c["name"])}'
                    f'<div class="d">{esc(detail)}</div></div></div>')
    if not agent_on:
        note = "Nobody runs these checks today: the scheduler only knows whether a job finished."
    else:
        failed = sum(c["ok"] is False for c in check["checks"])
        passed = sum(c["ok"] is True for c in check["checks"])
        note = f"{passed} passed, {failed} failed · run after every load · freshness, volume, schema, "                "uniqueness, values, distribution"
    return f'<div class="checks">{"".join(rows)}<div class="checks-note">{esc(note)}</div></div>'


def render_figure(slot, state, check):
    with slot.container():
        st.html(f'<div class="fig-label">Online sales today · as of {NOW:%H:%M}</div>')
        if state["hold"]:
            st.html(f'<div class="hold-box">⏸️ On hold: {hold_reason(state)}</div>'
                    '<div class="muted">The monitoring agent froze this figure so no wrong number '
                    'reaches the business. It comes back once the data passes the checks.</div>')
            return
        figure, orders, error = read_dashboard()
        if error:
            runner.mark_wrong_shown()
            st.html(f'<div class="err-box">⚠️ Dashboard error<br><code>{esc(error)}</code></div>')
            return
        if not check["ok"]:
            runner.mark_wrong_shown()  # a wrong number is on screen right now
        change = check["row_count"] / check["expected_row_count"] - 1 if check["expected_row_count"] else 0
        cls = "neg" if abs(change) > 0.30 else ""
        st.html(f"""
          <div class="big-figure">€{figure:,.0f}</div>
          <div class="fig-sub">{orders:,} online orders ·
            <span class="{cls}">{change:+.0%} vs. expected for Black Friday (~{check['expected_row_count']:,})</span>
          </div>""")


def render_chart(slot, check):
    """Monitoring view: actual vs expected, always both lines. Red actual line when the data looks wrong."""
    df = read_hourly()
    long = df.melt("time", var_name="series", value_name="orders")
    actual_color = BLUE if check["ok"] else RED
    colors = alt.Scale(domain=["Expected (baseline)", "Actual"], range=["#9ca3af", actual_color])
    chart = (
        alt.Chart(long)
        .mark_line(point=True, strokeWidth=3)
        .encode(
            x=alt.X("time:O", title=None, axis=alt.Axis(labelAngle=0, labelFontSize=13)),
            y=alt.Y("orders:Q", title="Orders so far today", axis=alt.Axis(labelFontSize=13, titleFontSize=13)),
            color=alt.Color("series:N", scale=colors, legend=alt.Legend(orient="top", title=None, labelFontSize=13)),
            strokeDash=alt.condition(alt.datum.series == "Expected (baseline)", alt.value([6, 4]), alt.value([1, 0])),
            tooltip=["time", "series", alt.Tooltip("orders:Q", format=",")],
        )
        .properties(height=280)
    )
    with slot.container():
        st.html('<div class="col-title">🤖 Monitoring · orders vs. expected</div>')
        st.caption("Expected = average of the last 8 Fridays at the same hour × the Black Friday uplift "
                   "from the trading calendar. Recalculated every time the check runs.")
        st.altair_chart(chart, width="stretch")


def tile(label, value, note, color):
    return (f'<div class="tile"><div class="label">{esc(label)}</div>'
            f'<div class="value" style="color:{color}">{esc(value)}</div><div class="note">{esc(note)}</div></div>')


def render_tiles(slot, state, entries):
    """Three numbers for slide 3, measured live. A Break clears the previous incident (runner.break_data),
    so if there is an incident now, the agent caught this break."""
    started = state["break_started"]
    incident = state["incident"]
    pause = st.session_state.pause_s
    pause_note = f" (incl. {pause:g} s demo pause per step)" if pause else ""

    if not started:
        tiles = [tile("Wrong numbers shown to the business", "—", "Click a Break button to start.", GREY),
                 tile("Time until the problem was caught", "—", "", GREY),
                 tile("Time until the right number was back", "—", "", GREY)]
    else:
        wrong = 1 if state["wrong_shown"] else 0
        t1 = tile("Wrong numbers shown to the business", str(wrong),
                  "A wrong or broken figure was on the dashboard." if wrong else "The dashboard never showed a wrong figure.",
                  RED if wrong else GREEN)
        detects = [i for i, e in enumerate(entries) if e["action"] == "detect"]
        if incident and detects:
            steps = entries[detects[-1]:]  # the entries of this incident
            hold = next((e for e in steps if e["action"] == "hold"), None)
            release = next((e for e in steps if e["action"] == "release"), None)
            approved = any(e["action"] == "approve" for e in steps)
            t2 = tile("Time until the problem was caught", f"{hold['elapsed_s']:.1f} s" if hold else "…",
                      "Caught by the agent and put on hold" + pause_note + ".", GREEN)
            if release:
                t3 = tile("Time until the right number was back", f"{release['elapsed_s']:.1f} s",
                          "Includes the time waiting for a human to approve." if approved
                          else "Fixed by the agent on its own, no human needed.", GREEN)
            else:
                t3 = tile("Time until the right number was back", "waiting", "for a human to approve the fix", AMBER)
        else:
            t2 = tile("Time until the problem was caught", "not caught",
                      "Nobody is watching. In the case, an analyst noticed at 11:00, 4 hours later.", RED)
            t3 = tile("Time until the right number was back", "still wrong",
                      "In the case, fixed at 16:00, after Marketing had already spent on the wrong number.", RED)
        tiles = [t1, t2, t3]
    slot.html(f'<div class="tiles">{"".join(tiles)}</div>')


def render_alert(state):
    incident = state["incident"]
    if not (incident and incident.get("answer")):
        st.html('<div class="muted">No alerts. When a check fails, the agent sends one alert here with '
                'the cause, the impact and what it will do.</div>')
        return
    answer, status = incident["answer"], incident["status"]
    entries = runner.read_log()
    sent = next((e["time"] for e in reversed(entries) if e["action"] == "diagnose"), f"{NOW:%H:%M}")
    action_text = {"rerun": "Rerun the e-commerce extract automatically (safe, high evidence)",
                   "request_approval": "Needs a human: approve the fix below"}.get(answer["action"], answer["action"])
    if status == "resolved" and answer["action"] == "request_approval":
        action_text = "Needed a human: the fix was approved and applied"
    chips = "".join(f'<span class="chip">{esc(t)}</span>' for t in answer["impact"])
    if status == "resolved":
        approved = any(e["action"] == "approve" for e in entries[-3:])
        how = "fix approved by a human" if approved else "rerun by the agent"
        footer = f'<div class="footer-ok">✅ Resolved: {how}, checks pass, dashboard released.</div>'
    elif status == "awaiting_approval":
        footer = '<div class="footer-wait">🙋 Waiting for your approval. The dashboard stays on hold until then.</div>'
    else:
        footer = '<div class="footer-wait">⏳ Working…</div>'
    st.html(f"""
    <div class="slack {'resolved' if status == 'resolved' else ''}">
      <div class="slack-head">
        <span class="avatar">🤖</span><b>Rivelle Monitoring Agent</b><span class="app-tag">APP</span>
        <span class="muted">{esc(sent)} · #data-oncall</span>
      </div>
      <div class="headline">⚠️ {esc(summary(incident['check']))}</div>
      <p><b>Cause:</b> {esc(answer['cause'])}</p>
      <p><b>Impact:</b> {chips}</p>
      <p><b>Proposed action:</b> {esc(action_text)}</p>
      <p><b>Evidence:</b> {esc(answer['evidence'])}</p>
      <div class="quote">{esc(answer['explanation'])}</div>
      {footer}
    </div>""")
    if status == "awaiting_approval":
        st.button("✅ Approve fix", type="primary", on_click=on_approve, width="stretch")


def render_timeline(entries):
    if not entries:
        st.html('<div class="muted">Nothing yet. Every step is written here and to action_log.json.</div>')
        return
    rows = "".join(
        f'<div class="tl-row"><span>{ICONS.get(e["action"], "•")}</span>'
        f'<span class="tl-time">{esc(e["time"])}</span>'
        f'<span class="tl-act act-{esc(e["action"])}">{esc(e["action"])}</span>'
        f'<span class="tl-by">{esc(e["by"])}</span><span>{esc(e["reason"])}</span></div>'
        for e in reversed(entries)  # newest first
    )
    st.html(f'<div class="tl">{rows}</div>')


# ---------- sidebar: demo controls the audience doesn't need to see ----------
with st.sidebar:
    st.header("Demo settings")
    st.toggle("📴 Offline mode (saved agent answers)", key="offline",
              help="Replays agent/samples/*.json instead of calling the Claude API. Use it if Wi-Fi is bad.")
    st.slider("Pause between agent steps (s)", 0.0, 3.0, key="pause_s", step=0.5,
              help="So the panel can follow each step. Set to 0 to measure raw speed.")
    st.caption(f"Mode: {'offline (saved answers)' if st.session_state.offline else 'online (Claude API)'}")
    st.caption("Click Reset between runs. Bugs in the app or runner → Shusei.")

# ---------- page ----------
render_header()

c0, c1, c2, c3 = st.columns([1.3, 1, 1, 0.8])
c0.toggle("🤖 Monitoring agent", key="agent_on")
c1.button("💥 Break: partial load", on_click=on_break_partial, width="stretch")
c2.button("💥 Break: schema change", on_click=on_break_schema, width="stretch")
c3.button("🔄 Reset", on_click=on_reset, width="stretch")
if "message" in st.session_state:
    kind, text = st.session_state.pop("message")
    (st.error if kind == "error" else st.caption)(text)

tiles_slot = st.empty()
st.html('<div class="section">Data pipeline</div>')
pipe_slot = st.empty()

left, right = st.columns([1.1, 1], gap="large")
with left:
    st.html('<div class="col-title">📊 Sales figure</div>')
    figure_slot = st.empty()
    st.html('<div style="height:1.2rem"></div>')
    chart_slot = st.empty()
with right:
    st.html('<div class="col-title">🤖 Monitoring agent</div>')
    st.html('<div class="section">Data checks on orders</div>')
    checks_slot = st.empty()
    live_slot = st.empty()
    alert_area = st.container()
    st.html('<div class="section">Action log · newest first</div>')
    timeline_area = st.container()

# ---------- the agent at work (live) ----------
_status = {}


def on_step(entry):
    if "box" not in _status:
        _status["box"] = live_slot.status("Agent working…", expanded=True)
    _status["box"].write(f"{ICONS.get(entry['action'], '•')} **{entry['time']}** "
                         f"`{entry['action']}` by {entry['by']}: {entry['reason']}")
    state_now = runner.load_state()
    check_now = run_checks()
    pipe_slot.html(pipeline_html(state_now, check_now))
    checks_slot.html(checks_html(check_now))
    render_figure(figure_slot, state_now, check_now)  # hold / release shows on the big figure at once


runner.set_hooks(on_step=on_step, pause_s=st.session_state.pause_s)
try:
    if st.session_state.pop("do_approve", False):
        runner.approve()
    if st.session_state.agent_on:
        runner.monitor(offline=st.session_state.offline)
except Exception as error:
    st.error(f"Runner error: {error}")
finally:
    runner.set_hooks()
if "box" in _status:
    _status["box"].update(label="Agent finished", state="complete", expanded=False)

# ---------- final render (the figure is drawn only now, so a wrong number never flashes) ----------
state = runner.load_state()
check = run_checks()
render_figure(figure_slot, state, check)
pipe_slot.html(pipeline_html(state, check))
checks_slot.html(checks_html(check))
render_chart(chart_slot, check)
entries = runner.read_log()
render_tiles(tiles_slot, runner.load_state(), entries)  # reload: render_figure may have marked a wrong figure
with alert_area:
    render_alert(state)
with timeline_area:
    render_timeline(entries)
