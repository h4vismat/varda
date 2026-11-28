import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from chat import render_sidebar_chat
from db import PATTERN_DESCRIPTIONS, alert_queue, ensure_db

st.set_page_config(page_title="Alertas — Varda", layout="wide")
st.title("Fila de alertas")

conn = ensure_db()

f1, f2, f3 = st.columns(3)
pattern = f1.selectbox("Padrão", ["all"] + list(PATTERN_DESCRIPTIONS), format_func=lambda p: "todos" if p == "all" else p.replace("_", " "))
severity = f2.selectbox("Severidade", ["all", "high", "medium", "low"], format_func=lambda s: {"all": "todas", "high": "alta", "medium": "média", "low": "baixa"}[s])
account = f3.text_input("ID da conta")

alerts = alert_queue(
    conn,
    pattern=None if pattern == "all" else pattern,
    severity=None if severity == "all" else severity,
    account_id=account.strip() or None,
)

verdict_icon = {"escalate": "🚨 escalar", "dismiss": "✅ descartar", "inconclusive": "❓ inconclusivo"}
rows = [
    {
        "alert_id": a["alert_id"],
        "padrão": a["pattern"],
        "severidade": {"high": "alta", "medium": "média", "low": "baixa"}.get(a["severity"], a["severity"]),
        "score": round(a["score"] or 0, 2),
        "evidências": a["n_movements"],
        "volume_brl": (a["total_amount_minor"] or 0) / 100,
        "veredito": verdict_icon.get(a["latest_verdict"] or "", "—"),
        "janela": f"{(a['window_start'] or '')[:16]} → {(a['window_end'] or '')[:16]}",
    }
    for a in alerts
]
st.caption(f"{len(rows)} alertas")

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
