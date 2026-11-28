import os
import sys
from pathlib import Path

import pandas as pd
import streamlit as st
import uuid
from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from chat import _fmt_args, render_sidebar_chat
from db import alert_accounts, alert_queue, ensure_db, get_alert, get_assessments, insert_note, list_notes
from llm.agent import run as run_agent
from viz import alert_graph

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

st.set_page_config(page_title="Detalhe do Caso — Varda", layout="wide")

conn = ensure_db()
all_alerts = alert_queue(conn)
alert_ids = [a["alert_id"] for a in all_alerts]

default = st.session_state.get("selected_alert")
idx = alert_ids.index(default) if default in alert_ids else 0
alert_id = st.selectbox("Alerta", alert_ids, index=idx)
st.session_state["selected_alert"] = alert_id

alert = get_alert(conn, alert_id)
movs = alert["movements"]
accts = alert_accounts(conn, alert_id)
assessments = get_assessments(conn, alert_id)

sev_icon = {"high": "🔴", "medium": "🟠", "low": "🟡"}.get(alert["severity"], "⚪")
st.title(f"{sev_icon} {alert['pattern'].replace('_', ' ').title()} — {alert_id}")
if alert.get("typology"):
    st.caption(f"Tipologia: {alert['typology']}")
if alert.get("summary"):
    st.info(alert["summary"])

c1, c2, c3, c4 = st.columns(4)
c1.metric("Movimentações de evidência", alert["n_movements"])
c2.metric("Volume sinalizado", f"R$ {(alert['total_amount_minor'] or 0) / 100:,.2f}")
c3.metric("Score", f"{alert['score']:.1f}" if alert.get("score") is not None else "—")
c4.metric("Contas", alert["n_accounts"])
st.caption(f"Janela: {alert['window_start']} → {alert['window_end']} · Hub: `{alert.get('primary_account_id')}`")

tab_graph, tab_table, tab_accounts, tab_timeline, tab_assess = st.tabs(
    ["Rede", "Movimentações de evidência", "Partes envolvidas", "Linha do tempo", f"Avaliações ({len(assessments)})"]
)

with tab_graph:
    alert_graph(movs, party_map={a["account_id"]: a["party_id"] for a in accts})
    st.caption(
        "Nó vermelho = conta de maior grau no conjunto de evidências (hub suspeito). "
        "Nós mostram conta + parte; setas mostram valores transferidos."
    )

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
    verdict_pt = {"escalate": "escalar", "dismiss": "descartar", "inconclusive": "inconclusivo"}
    if not assessments:
        st.caption("Nenhuma avaliação ainda — pergunte ao investigador na barra lateral ou gere um relatório SAR.")
    for a in assessments:
        icon = {"escalate": "🚨", "dismiss": "✅", "inconclusive": "❓"}.get(a["verdict"], "•")
        with st.container(border=True):
            st.markdown(f"**{icon} {verdict_pt.get(a['verdict'], a['verdict'])}** — {a.get('typology') or ''} · `{a['created_at']}`")
            if a.get("rationale"):
                st.markdown(a["rationale"])
            if a.get("report_md"):
                with st.expander("Relatório SAR"):
                    st.markdown(a["report_md"])

notes = list_notes(conn, alert_id)
st.divider()
st.subheader("Notas do analista")
for n in notes:
    st.markdown(f"- **{n['author'] or 'analista'}** `{n['created_at']}`: {n['body']}")
with st.form("add_note", clear_on_submit=True):
    note_body = st.text_area("Nota", placeholder="Escreva uma nota de analista…")
    note_author = st.text_input("Autor (opcional)")
    if st.form_submit_button("Adicionar nota") and note_body.strip():
        insert_note(conn, f"n_{uuid.uuid4().hex[:16]}", alert_id, note_author.strip() or None, note_body.strip())
        st.rerun()

st.divider()
st.subheader("Relatório SAR")
api_key = os.environ.get("OPENAI_API_KEY")
if not api_key:
    st.caption("Defina `OPENAI_API_KEY` no `.env` para gerar relatórios.")
else:
    if st.button("Gerar relatório SAR", type="primary"):
        report = ""
        with st.status("Investigando e redigindo relatório…", expanded=True) as status:
            for ev in run_agent(
                [{"role": "user", "content": f"Gere um relatório SAR para o alerta {alert_id}."}],
                conn,
                alert_id=alert_id,
                sar=True,
                api_key=api_key,
            ):
                if ev["type"] == "tool_call":
                    st.write(f"🔎 `{ev['name']}({_fmt_args(ev['args'])})`")
                elif ev["type"] == "error":
                    status.update(label="Erro", state="error")
                    st.error(ev["text"])
                elif ev["type"] == "text":
                    report = ev["text"]
            if report:
                status.update(label="Relatório gerado", state="complete")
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
