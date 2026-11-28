import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from chat import render_sidebar_chat
from db import account_summary, alert_queue, ego_network, ensure_db
from viz import network_graph

st.set_page_config(page_title="Explorador — Varda", layout="wide")
st.title("Explorador de rede")

conn = ensure_db()

alerts = alert_queue(conn)
alert_opts = {"—": None}
alert_opts.update({
    f"{a['alert_id']}  {a['pattern']}  ({(a['primary_account_id'] or '')[:12]}…)": a["primary_account_id"]
    for a in alerts if a["primary_account_id"]
})

c1, c2, c3, c4 = st.columns([3, 1, 1, 2])
jump = c1.selectbox("Centralizar no hub do alerta", list(alert_opts))
depth = c2.slider("Profundidade", 1, 3, 2)
direction = c3.selectbox("Direção", ["both", "out", "in"], format_func=lambda d: {"both": "ambos", "out": "saída", "in": "entrada"}[d])
manual = c4.text_input("…ou ID da conta")

if alert_opts[jump]:
    center = alert_opts[jump]
elif manual.strip():
    center = manual.strip()
else:
    center = st.session_state.get("explorer_center")

if not center:
    st.info("Escolha o hub de um alerta ou cole um ID de conta para explorar a rede.")
    render_sidebar_chat()
    st.stop()

st.session_state["explorer_center"] = center

summary = account_summary(conn, center)
if not summary:
    st.error(f"Unknown account: {center}")
    render_sidebar_chat()
    st.stop()

ego = ego_network(conn, center, depth=depth, direction=direction)

m1, m2, m3, m4 = st.columns(4)
m1.metric("nós", len(ego["nodes"]))
m2.metric("arestas", len(ego["edges"]))
m3.metric("recebido", f"R$ {summary['received_total_minor']/100:,.0f}")
m4.metric("enviado", f"R$ {summary['sent_total_minor']/100:,.0f}")

if ego["nodes"]:
    st.caption(
        "amarelo = centro · vermelho = em alerta · azul = mesma parte do centro · "
        "preto = pessoa · cinza = comerciante (losango). "
        "Tamanho do nó ~ volume, espessura da aresta ~ valor."
    )
    network_graph(ego, center_party=summary["party_id"])

    neighbors = sorted(
        n["account_id"] for n in ego["nodes"] if n["account_id"] != center
    )
    jump_to = st.selectbox("Recentralizar em vizinho", ["—"] + neighbors)
    if jump_to != "—":
        st.session_state["explorer_center"] = jump_to
        st.rerun()

    st.subheader("Corredores mais pesados")
    st.dataframe(
        pd.DataFrame([
            {
                "src": e["src"], "dst": e["dst"],
                "movements": e["n_movements"],
                "total_brl": e["total_minor"] / 100,
                "first": e["first_at"][:16], "last": e["last_at"][:16],
            }
            for e in ego["edges"][:25]
        ]),
        width="stretch", hide_index=True,
    )
else:
    st.info("Nenhuma movimentação encontrada para esta conta na direção selecionada.")

render_sidebar_chat()
