import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))

from chat import render_sidebar_chat
from db import PATTERN_DESCRIPTIONS, alerts_by_pattern, alerts_by_severity, dataset_stats, ensure_db

st.set_page_config(page_title="Varda — Monitor de Fraude", layout="wide")

conn = ensure_db()
stats = dataset_stats(conn)

st.title("Varda — Monitor de Padrões de Fraude")
st.caption("Monitorando fluxos de transações em busca de tipologias de mulas e lavagem de dinheiro.")

c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Partes", stats["parties"])
c2.metric("Contas", stats["accounts"])
c3.metric("Movimentações", stats["movements"])
c4.metric("Volume", f"R$ {stats['volume_minor'] / 100:,.0f}")
c5.metric("Alertas abertos", stats["alerts"])
st.caption(f"Janela de dados: {stats['first_settled_at']} → {stats['last_settled_at']}")

st.subheader("Padrões de fraude monitorados")
by_pattern = {r["pattern"]: r for r in alerts_by_pattern(conn)}
cols = st.columns(3)
for i, (pattern, desc) in enumerate(PATTERN_DESCRIPTIONS.items()):
    with cols[i % 3]:
        row = by_pattern.get(pattern)
        n = row["n"] if row else 0
        total = f"R$ {row['total_minor'] / 100:,.0f}" if row else "—"
        typology = row["typology"] if row else ""
        with st.container(border=True):
            st.markdown(f"**{pattern.replace('_', ' ').title()}**")
            st.caption(desc)
            if typology:
                st.caption(f"_{typology}_")
            st.metric("Alertas", n)
            st.caption(f"Volume sinalizado: {total}")

st.subheader("Alertas por severidade")
sev = {r["severity"]: r["n"] for r in alerts_by_severity(conn)}
s1, s2, s3 = st.columns(3)
s1.metric("🔴 Alta", sev.get("high", 0))
s2.metric("🟠 Média", sev.get("medium", 0))
s3.metric("🟡 Baixa", sev.get("low", 0))

st.subheader("Alertas por padrão")
df = pd.DataFrame(
    [
        {"pattern": r["pattern"], "alerts": r["n"], "volume_brl": (r["total_minor"] or 0) / 100}
        for r in alerts_by_pattern(conn)
    ]
)
st.bar_chart(df.set_index("pattern")[["alerts"]])

render_sidebar_chat()
