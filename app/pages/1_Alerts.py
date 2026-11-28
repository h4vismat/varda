import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from chat import render_sidebar_chat
from db import PATTERN_DESCRIPTIONS, alert_queue, ensure_db

st.set_page_config(page_title="Alerts — Varda", layout="wide")
st.title("Alerts queue")

conn = ensure_db()

f1, f2, f3 = st.columns(3)
pattern = f1.selectbox("Pattern", ["all"] + list(PATTERN_DESCRIPTIONS))
severity = f2.selectbox("Severity", ["all", "high", "medium", "low"])
account = f3.text_input("Account ID")

alerts = alert_queue(
    conn,
    pattern=None if pattern == "all" else pattern,
    severity=None if severity == "all" else severity,
    account_id=account.strip() or None,
)

verdict_icon = {"escalate": "🚨 escalate", "dismiss": "✅ dismiss", "inconclusive": "❓ inconclusive"}
rows = [
    {
        "alert_id": a["alert_id"],
        "pattern": a["pattern"],
        "severity": a["severity"],
        "score": round(a["score"] or 0, 2),
        "evidence": a["n_movements"],
        "volume_brl": (a["total_amount_minor"] or 0) / 100,
        "verdict": verdict_icon.get(a["latest_verdict"] or "", "—"),
        "window": f"{(a['window_start'] or '')[:16]} → {(a['window_end'] or '')[:16]}",
    }
    for a in alerts
]
st.caption(f"{len(rows)} alerts")

selection = st.dataframe(
    pd.DataFrame(rows),
    width="stretch",
    hide_index=True,
    on_select="rerun",
    selection_mode="single-row",
    column_config={"volume_brl": st.column_config.NumberColumn(format="R$ %.2f")},
)

selected = selection.selection.rows
if selected:
    st.session_state["selected_alert"] = rows[selected[0]]["alert_id"]
    st.switch_page("pages/2_Case_Detail.py")

render_sidebar_chat()
