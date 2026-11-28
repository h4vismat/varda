"""Graph rendering helpers (pyvis) for evidence subnetworks."""
from __future__ import annotations

import tempfile

import streamlit.components.v1 as components
from pyvis.network import Network


def alert_graph(movements: list[dict]) -> None:
    """Render the alert's evidence movements as a directed network."""
    degree: dict[str, int] = {}
    for m in movements:
        degree[m["source_account_id"]] = degree.get(m["source_account_id"], 0) + 1
        degree[m["destination_account_id"]] = degree.get(m["destination_account_id"], 0) + 1
    hub = max(degree, key=degree.get) if degree else None

    net = Network(height="450px", width="100%", directed=True, bgcolor="#0e141c", font_color="#cbd5e1")
    net.barnes_hut()
    for m in movements:
        for a in (m["source_account_id"], m["destination_account_id"]):
            if a not in net.get_nodes():
                net.add_node(
                    a,
                    label=a[:12] + "…",
                    title=a,
                    size=28 if a == hub else 14,
                    color="#e5484d" if a == hub else "#4cc9c0",
                )
        net.add_edge(
            m["source_account_id"],
            m["destination_account_id"],
            title=f"{m['movement_id']} — R$ {m['amount_minor'] / 100:,.2f}",
        )

    with tempfile.NamedTemporaryFile(suffix=".html", delete=False) as f:
        net.write_html(f.name, open_browser=False)
        html = open(f.name).read()
    components.html(html, height=470, scrolling=False)
