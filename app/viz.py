"""Graph rendering helpers (pyvis) for evidence subnetworks."""
from __future__ import annotations

import math
import tempfile

import streamlit.components.v1 as components
from pyvis.network import Network


def _render(net: Network, height: int = 470) -> None:
    with tempfile.NamedTemporaryFile(suffix=".html", delete=False) as f:
        net.write_html(f.name, open_browser=False)
        html = open(f.name).read()
    components.html(html, height=height, scrolling=False)


def _node_label(account_id: str, party_id: str | None = None) -> str:
    label = account_id[:10] + "…"
    if party_id:
        label += f"\n{party_id[:10]}…"
    return label


_EDGE_FONT = {"size": 9, "color": "#8ea3b8", "align": "middle"}
_NODE_FONT = {"size": 11, "color": "#cbd5e1"}


def alert_graph(movements: list[dict], party_map: dict | None = None) -> None:
    """Render the alert's evidence movements as a directed network.

    Nodes are labeled account + party (when party_map provided); edges are
    labeled with the transfer amount.
    """
    party_map = party_map or {}
    degree: dict[str, int] = {}
    for m in movements:
        degree[m["source_account_id"]] = degree.get(m["source_account_id"], 0) + 1
        degree[m["destination_account_id"]] = degree.get(m["destination_account_id"], 0) + 1
    hub = max(degree, key=degree.get) if degree else None

    net = Network(height="450px", width="100%", directed=True, bgcolor="#0e141c", font_color="#cbd5e1")
    net.barnes_hut()
    max_amt = max((m["amount_minor"] for m in movements), default=1)
    for m in movements:
        for a in (m["source_account_id"], m["destination_account_id"]):
            if a not in net.get_nodes():
                net.add_node(
                    a,
                    label=_node_label(a, party_map.get(a)),
                    title=f"{a}\nparty {party_map.get(a, '?')}",
                    size=28 if a == hub else 14,
                    color="#e5484d" if a == hub else "#4cc9c0",
                    font=_NODE_FONT,
                )
        net.add_edge(
            m["source_account_id"],
            m["destination_account_id"],
            label=f"R$ {m['amount_minor'] / 100:,.2f}",
            title=f"{m['movement_id']} — R$ {m['amount_minor'] / 100:,.2f}",
            width=1 + 4 * m["amount_minor"] / max_amt,
            font=_EDGE_FONT,
        )

    _render(net)


def network_graph(ego: dict, center_party: str | None = None) -> None:
    """Render db.ego_network() output: node size ~ volume, edge width ~ amount.

    Colors: red = appears in an alert, orange = same party as center,
    teal = individual, slate = merchant.
    """
    center = ego["center"]
    max_total = max((e["total_minor"] for e in ego["edges"]), default=1)
    max_vol = max(
        (n["in_minor"] + n["out_minor"] for n in ego["nodes"]), default=1
    )

    net = Network(height="550px", width="100%", directed=True,
                  bgcolor="#0e141c", font_color="#cbd5e1")
    net.barnes_hut()
    for n in ego["nodes"]:
        aid = n["account_id"]
        if aid == center:
            color = "#ffd166"
        elif n.get("in_alert"):
            color = "#e5484d"
        elif center_party and n["party_id"] == center_party:
            color = "#f4a261"
        else:
            color = "#4cc9c0" if n["account_type"] == "individual" else "#7c8db5"
        net.add_node(
            aid,
            label=_node_label(aid, n["party_id"]),
            title=(
                f"{aid}\nparty {n['party_id']} ({n['account_type']})\n"
                f"in R$ {n['in_minor']/100:,.2f} / out R$ {n['out_minor']/100:,.2f}"
            ),
            size=12 + 26 * math.sqrt((n["in_minor"] + n["out_minor"]) / max_vol),
            color=color,
            shape="diamond" if n["account_type"] == "merchant" else "dot",
            borderWidth=3 if aid == center else 1,
            font=_NODE_FONT,
        )
    for e in ego["edges"]:
        net.add_edge(
            e["src"], e["dst"],
            label=(
                f"R$ {e['total_minor']/100:,.0f}"
                + (f" ×{e['n_movements']}" if e["n_movements"] > 1 else "")
            ),
            title=(
                f"{e['n_movements']} movements — R$ {e['total_minor']/100:,.2f}\n"
                f"{e['first_at'][:16]} → {e['last_at'][:16]}"
            ),
            width=1 + 6 * e["total_minor"] / max_total,
            font=_EDGE_FONT,
        )
    _render(net, height=570)
