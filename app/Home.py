import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))

from chat import render_sidebar_chat
from db import PATTERN_DESCRIPTIONS, alerts_by_pattern, alerts_by_severity, dataset_stats, ensure_db

st.set_page_config(page_title="Varda — Fraud Monitor", layout="wide")

conn = ensure_db()
stats = dataset_stats(conn)

st.title("Varda — Fraud Pattern Monitor")
st.caption("Monitoring transaction flows for money-mule and laundering typologies.")

c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Parties", stats["parties"])
c2.metric("Accounts", stats["accounts"])
c3.metric("Movements", stats["movements"])
c4.metric("Volume", f"R$ {stats['volume_minor'] / 100:,.0f}")
c5.metric("Open alerts", stats["alerts"])
st.caption(f"Data window: {stats['first_settled_at']} → {stats['last_settled_at']}")

st.subheader("Monitored fraud patterns")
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
            st.metric("Alerts", n)
            st.caption(f"Flagged volume: {total}")

st.subheader("Alerts by severity")
sev = {r["severity"]: r["n"] for r in alerts_by_severity(conn)}
s1, s2, s3 = st.columns(3)
s1.metric("🔴 High", sev.get("high", 0))
s2.metric("🟠 Medium", sev.get("medium", 0))
s3.metric("🟡 Low", sev.get("low", 0))

st.subheader("Alerts by pattern")
df = pd.DataFrame(
    [
        {"pattern": r["pattern"], "alerts": r["n"], "volume_brl": (r["total_minor"] or 0) / 100}
        for r in alerts_by_pattern(conn)
    ]
)
st.bar_chart(df.set_index("pattern")[["alerts"]])

render_sidebar_chat()
