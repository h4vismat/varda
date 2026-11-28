import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from chat import render_sidebar_chat
from db import account_summary, alert_queue, ego_network, ensure_db
from viz import network_graph

st.set_page_config(page_title="Explorer — Varda", layout="wide")
st.title("Network explorer")

conn = ensure_db()

alerts = alert_queue(conn)
alert_opts = {"—": None}
alert_opts.update({
    f"{a['alert_id']}  {a['pattern']}  ({(a['primary_account_id'] or '')[:12]}…)": a["primary_account_id"]
    for a in alerts if a["primary_account_id"]
})

c1, c2, c3, c4 = st.columns([3, 1, 1, 2])
jump = c1.selectbox("Center on alert hub", list(alert_opts))
depth = c2.slider("Depth", 1, 3, 2)
direction = c3.selectbox("Direction", ["both", "out", "in"])
manual = c4.text_input("…or account ID")

if alert_opts[jump]:
    center = alert_opts[jump]
elif manual.strip():
    center = manual.strip()
else:
    center = st.session_state.get("explorer_center")

if not center:
    st.info("Pick an alert hub or paste an account ID to explore its network.")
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
m1.metric("nodes", len(ego["nodes"]))
m2.metric("edges", len(ego["edges"]))
m3.metric("account in", f"R$ {summary['received_total_minor']/100:,.0f}")
m4.metric("account out", f"R$ {summary['sent_total_minor']/100:,.0f}")

if ego["nodes"]:
    st.caption(
        "gold = center · red = in an alert · orange = same party as center · "
        "teal = individual · slate = merchant (diamond). "
        "Node size ~ volume, edge width ~ amount."
    )
    network_graph(ego, center_party=summary["party_id"])

    neighbors = sorted(
        n["account_id"] for n in ego["nodes"] if n["account_id"] != center
    )
    jump_to = st.selectbox("Re-center on neighbor", ["—"] + neighbors)
    if jump_to != "—":
        st.session_state["explorer_center"] = jump_to
        st.rerun()

    st.subheader("Heaviest corridors")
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
    st.info("No movements found for this account in the selected direction.")

render_sidebar_chat()
