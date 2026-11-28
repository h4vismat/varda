"""Read-only investigation tools + insert_assessment, exposed to the LLM agent.

All heavy lifting lives in app.db — this module is a thin LLM-facing adapter
that returns JSON strings and caps result sizes.
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from typing import Any

try:
    from app import db
except ImportError:  # running with app/ itself on sys.path (streamlit, uvicorn api:app)
    import db

MAX_MOVEMENTS = 100

TOOL_DEFS = [
    {
        "type": "function",
        "function": {
            "name": "get_alert",
            "description": "Get an alert's metadata (pattern, severity, typology, score, summary) plus its evidence movements.",
            "parameters": {
                "type": "object",
                "properties": {"alert_id": {"type": "string"}},
                "required": ["alert_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "account_summary",
            "description": "Summary of an account: owning party, in/out counts and volumes.",
            "parameters": {
                "type": "object",
                "properties": {"account_id": {"type": "string"}},
                "required": ["account_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_movements",
            "description": "List movements for an account, filtered by direction and optional ISO time range.",
            "parameters": {
                "type": "object",
                "properties": {
                    "account_id": {"type": "string"},
                    "direction": {"type": "string", "enum": ["in", "out", "both"], "default": "both"},
                    "since": {"type": "string", "description": "ISO datetime lower bound (optional)"},
                    "until": {"type": "string", "description": "ISO datetime upper bound (optional)"},
                },
                "required": ["account_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "trace_flow",
            "description": "Ego subgraph around an account up to N hops — for chain/cycle reasoning.",
            "parameters": {
                "type": "object",
                "properties": {
                    "account_id": {"type": "string"},
                    "depth": {"type": "integer", "default": 2, "maximum": 4},
                },
                "required": ["account_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_party",
            "description": "All accounts owned by a party — some parties hold multiple accounts.",
            "parameters": {
                "type": "object",
                "properties": {"party_id": {"type": "string"}},
                "required": ["party_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "alert_queue",
            "description": "List the alert queue (with latest verdicts), optionally filtered by pattern or severity.",
            "parameters": {
                "type": "object",
                "properties": {
                    "pattern": {"type": "string"},
                    "severity": {"type": "string", "enum": ["high", "medium", "low"]},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_sql",
            "description": "Escape hatch: run a read-only SELECT against SQLite. Tables: "
            "parties(party_id, tax_number_type, tax_number), "
            "accounts(account_id, party_id, account_type), "
            "movements(movement_id, source_account_id, destination_account_id, amount_minor, currency, settled_at), "
            "alerts(alert_id, pattern, severity, typology, primary_account_id, window_start, window_end, score, "
            "n_movements, n_accounts, total_amount_minor, summary), "
            "alert_movements(alert_id, movement_id), "
            "assessments(assessment_id, alert_id, verdict, typology, rationale, report_md, model, created_at), "
            "notes(note_id, alert_id, author, body, created_at).",
            "parameters": {
                "type": "object",
                "properties": {"sql": {"type": "string"}},
                "required": ["sql"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "insert_assessment",
            "description": "Persist your verdict on an alert. Call ONCE at the end of an assessment, "
            "after gathering evidence. verdict must be escalate|dismiss|inconclusive.",
            "parameters": {
                "type": "object",
                "properties": {
                    "alert_id": {"type": "string"},
                    "verdict": {"type": "string", "enum": ["escalate", "dismiss", "inconclusive"]},
                    "typology": {"type": "string", "description": "FATF-style typology label"},
                    "rationale": {"type": "string", "description": "Why this verdict, citing evidence"},
                    "report_md": {"type": "string", "description": "SAR markdown narrative (when generating a report)"},
                },
                "required": ["alert_id", "verdict"],
            },
        },
    },
]


def dispatch(conn: sqlite3.Connection, name: str, args: dict) -> str:
    """Run one tool call, returning a JSON string for the model."""
    try:
        result = _DISPATCH[name](conn, **args)
        conn.commit()  # insert_assessment writes; commit keeps it atomic per call
    except KeyError:
        result = {"error": f"unknown tool {name}"}
    except Exception as e:  # surface tool errors to the model, don't crash the loop
        result = {"error": str(e)}
    return json.dumps(result, default=str)


def _cap(rows: list[dict], n: int = MAX_MOVEMENTS) -> list[dict]:
    return rows[:n]


def _get_alert(conn: sqlite3.Connection, alert_id: str) -> Any:
    alert = db.get_alert(conn, alert_id)
    if alert is None:
        return {"error": f"no alert {alert_id}"}
    alert["movements"] = _cap(alert["movements"])
    alert["accounts"] = db.alert_accounts(conn, alert_id)
    return alert


def _account_summary(conn: sqlite3.Connection, account_id: str) -> Any:
    return db.account_summary(conn, account_id) or {"error": f"no account {account_id}"}


def _list_movements(
    conn: sqlite3.Connection,
    account_id: str,
    direction: str = "both",
    since: str | None = None,
    until: str | None = None,
) -> Any:
    return {
        "movements": db.list_movements(
            conn, account_id, direction=direction, since=since, until=until,
            limit=MAX_MOVEMENTS,
        )
    }


def _trace_flow(conn: sqlite3.Connection, account_id: str, depth: int = 2) -> Any:
    depth = max(1, min(int(depth), 4))
    frontier = {account_id}
    seen = {account_id}
    edges: dict[str, dict] = {}
    for _ in range(depth):
        if not frontier:
            break
        ph = ",".join("?" * len(frontier))
        rows = db.dicts(conn.execute(
            f"SELECT * FROM movements WHERE source_account_id IN ({ph}) "
            f"OR destination_account_id IN ({ph})",
            list(frontier) * 2,
        ))
        nxt = set()
        for r in rows:
            edges[r["movement_id"]] = r
            for a in (r["source_account_id"], r["destination_account_id"]):
                if a not in seen:
                    seen.add(a)
                    nxt.add(a)
        frontier = nxt
    return {
        "accounts": sorted(seen),
        "movements": _cap(list(edges.values())),
        "touches_origin_again": any(
            account_id in (e["source_account_id"], e["destination_account_id"])
            for e in edges.values()
        ),
        "depth": depth,
    }


def _get_party(conn: sqlite3.Connection, party_id: str) -> Any:
    return db.get_party(conn, party_id) or {"error": f"no party {party_id}"}


def _alert_queue(conn: sqlite3.Connection, pattern: str | None = None, severity: str | None = None) -> Any:
    return {"alerts": _cap(db.alert_queue(conn, pattern=pattern, severity=severity))}


def _query_sql(conn: sqlite3.Connection, sql: str) -> Any:
    return json.loads(db.query_sql(conn, sql))


def _insert_assessment(
    conn: sqlite3.Connection,
    alert_id: str,
    verdict: str,
    typology: str | None = None,
    rationale: str | None = None,
    report_md: str | None = None,
    model: str | None = None,
) -> Any:
    assessment_id = f"s_{uuid.uuid4().hex[:16]}"
    db.insert_assessment(
        conn, assessment_id, alert_id, verdict,
        typology=typology, rationale=rationale, report_md=report_md, model=model,
    )
    return {"assessment_id": assessment_id, "alert_id": alert_id, "verdict": verdict, "persisted": True}


_DISPATCH = {
    "get_alert": _get_alert,
    "account_summary": _account_summary,
    "list_movements": _list_movements,
    "trace_flow": _trace_flow,
    "get_party": _get_party,
    "alert_queue": _alert_queue,
    "query_sql": _query_sql,
    "insert_assessment": _insert_assessment,
}
