import os
import sys
from pathlib import Path

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import uuid

from chat import _fmt_args, render_sidebar_chat
from db import alert_accounts, alert_queue, ensure_db, get_alert, get_assessments, insert_note, list_notes
from llm.agent import run as run_agent
from viz import alert_graph

load_dotenv()

st.set_page_config(page_title="Case Detail — Varda", layout="wide")

conn = ensure_db()
all_alerts = alert_queue(conn)
alert_ids = [a["alert_id"] for a in all_alerts]

default = st.session_state.get("selected_alert")
idx = alert_ids.index(default) if default in alert_ids else 0
alert_id = st.selectbox("Alert", alert_ids, index=idx)
st.session_state["selected_alert"] = alert_id

alert = get_alert(conn, alert_id)
movs = alert["movements"]
accts = alert_accounts(conn, alert_id)
assessments = get_assessments(conn, alert_id)

sev_icon = {"high": "🔴", "medium": "🟠", "low": "🟡"}.get(alert["severity"], "⚪")
st.title(f"{sev_icon} {alert['pattern'].replace('_', ' ').title()} — {alert_id}")
if alert.get("typology"):
    st.caption(f"Typology: {alert['typology']}")
if alert.get("summary"):
    st.info(alert["summary"])

c1, c2, c3, c4 = st.columns(4)
c1.metric("Evidence movements", alert["n_movements"])
c2.metric("Flagged volume", f"R$ {(alert['total_amount_minor'] or 0) / 100:,.2f}")
c3.metric("Score", f"{alert['score']:.1f}" if alert.get("score") is not None else "—")
c4.metric("Accounts", alert["n_accounts"])
st.caption(f"Window: {alert['window_start']} → {alert['window_end']} · Hub: `{alert.get('primary_account_id')}`")

tab_graph, tab_table, tab_accounts, tab_timeline, tab_assess = st.tabs(
    ["Network", "Evidence movements", "Involved parties", "Timeline", f"Assessments ({len(assessments)})"]
)

with tab_graph:
    alert_graph(movs)
    st.caption("Red node = highest-degree account in the evidence set (suspected hub).")

with tab_table:
    df = pd.DataFrame(movs)
    df["amount_brl"] = df["amount_minor"] / 100
    st.dataframe(
        df[["movement_id", "source_account_id", "destination_account_id", "amount_brl", "settled_at"]],
        width="stretch",
        hide_index=True,
        column_config={"amount_brl": st.column_config.NumberColumn(format="R$ %.2f")},
    )

with tab_accounts:
    st.dataframe(pd.DataFrame(accts), width="stretch", hide_index=True)

with tab_timeline:
    tl = pd.DataFrame(
        {
            "settled_at": pd.to_datetime([m["settled_at"] for m in movs]),
            "amount_brl": [m["amount_minor"] / 100 for m in movs],
        }
    )
    st.scatter_chart(tl.set_index("settled_at"))

with tab_assess:
    if not assessments:
        st.caption("No assessments yet — ask the investigator in the sidebar, or generate a SAR report.")
    for a in assessments:
        icon = {"escalate": "🚨", "dismiss": "✅", "inconclusive": "❓"}.get(a["verdict"], "•")
        with st.container(border=True):
            st.markdown(f"**{icon} {a['verdict']}** — {a.get('typology') or ''} · `{a['created_at']}`")
            if a.get("rationale"):
                st.markdown(a["rationale"])
            if a.get("report_md"):
                with st.expander("SAR report"):
                    st.markdown(a["report_md"])

    st.divider()
    st.subheader("Analyst notes")
    notes = list_notes(conn, alert_id)
    for n in notes:
        st.markdown(f"- **{n['author'] or 'analyst'}** `{n['created_at']}`: {n['body']}")
    with st.form("add_note", clear_on_submit=True):
        body = st.text_area("Note", placeholder="Add an analyst note…")
        author = st.text_input("Author (optional)")
        if st.form_submit_button("Add note") and body.strip():
            insert_note(conn, f"n_{uuid.uuid4().hex[:16]}", alert_id, author.strip() or None, body.strip())
            conn.commit()
            st.rerun()

st.divider()
st.subheader("SAR report")
api_key = os.environ.get("OPENAI_API_KEY")
if not api_key:
    st.caption("Set `OPENAI_API_KEY` in `.env` to generate reports.")
else:
    if st.button("Generate SAR report", type="primary"):
        report = ""
        with st.status("Investigating and drafting report…", expanded=True) as status:
            for ev in run_agent(
                [{"role": "user", "content": f"Generate a SAR report for alert {alert_id}."}],
                conn,
                alert_id=alert_id,
                sar=True,
                api_key=api_key,
            ):
                if ev["type"] == "tool_call":
                    st.write(f"🔎 `{ev['name']}({_fmt_args(ev['args'])})`")
                elif ev["type"] == "error":
                    status.update(label="Error", state="error")
                    st.error(ev["text"])
                elif ev["type"] == "text":
                    report = ev["text"]
            if report:
                status.update(label="Report generated", state="complete")
        st.session_state[f"sar_{alert_id}"] = report
        st.rerun()

    report = st.session_state.get(f"sar_{alert_id}")
    if report:
        st.markdown(report)
        st.download_button(
            "Download .md",
            report,
            file_name=f"sar_{alert_id}.md",
            mime="text/markdown",
        )

render_sidebar_chat(alert_id=alert_id)
