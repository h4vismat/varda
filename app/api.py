"""FastAPI backend for the Varda React dashboard.

Run:  .venv/bin/uvicorn api:app --reload --port 8000   (from the app/ dir)
"""
from __future__ import annotations

import asyncio
import json
import os
import queue
import sys
import threading
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

sys.path.insert(0, str(Path(__file__).resolve().parent))

import db
from llm.agent import run as run_agent

load_dotenv()

app = FastAPI(title="Varda API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class ChatRequest(BaseModel):
    messages: list[dict]
    alert_id: str | None = None
    sar: bool = False


@app.get("/api/stats")
def stats():
    conn = db.ensure_db()
    s = db.dataset_stats(conn)
    by_pattern = {r["pattern"]: r for r in db.alerts_by_pattern(conn)}
    patterns = [
        {
            "pattern": p,
            "description": desc,
            "typology": by_pattern.get(p, {}).get("typology"),
            "alerts": by_pattern.get(p, {}).get("n", 0),
            "total_minor": by_pattern.get(p, {}).get("total_minor", 0),
        }
        for p, desc in db.PATTERN_DESCRIPTIONS.items()
    ]
    severity = {r["severity"]: r["n"] for r in db.alerts_by_severity(conn)}
    return {**s, "patterns": patterns, "severity": severity}


@app.get("/api/alerts")
def alerts(pattern: str | None = None, severity: str | None = None, account: str | None = None):
    conn = db.ensure_db()
    return db.alert_queue(conn, pattern=pattern, severity=severity, account_id=account)


@app.get("/api/alerts/{alert_id}")
def alert_detail(alert_id: str):
    conn = db.ensure_db()
    alert = db.get_alert(conn, alert_id)
    if not alert:
        raise HTTPException(404, "alert not found")
    return {
        "alert": {k: v for k, v in alert.items() if k != "movements"},
        "movements": alert["movements"],
        "accounts": db.alert_accounts(conn, alert_id),
        "assessments": db.get_assessments(conn, alert_id),
        "notes": db.list_notes(conn, alert_id),
    }


@app.get("/api/eval")
def eval_report():
    conn = db.ensure_db()
    report = db.DB_PATH.parent / "eval_report.json"
    if not report.exists():
        raise HTTPException(404, "no eval report — run python -m app.evaluate")
    return json.loads(report.read_text())


@app.post("/api/chat")
def chat(req: ChatRequest):
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        raise HTTPException(503, "OPENAI_API_KEY not configured")

    def stream():
        q: queue.Queue = queue.Queue()

        def producer():
            try:
                conn = db.ensure_db()
                for ev in run_agent(
                    req.messages, conn, alert_id=req.alert_id, sar=req.sar, api_key=api_key
                ):
                    q.put(ev)
            except Exception as e:  # noqa: BLE001 - surface to client
                q.put({"type": "error", "text": str(e)})
            finally:
                q.put(None)

        threading.Thread(target=producer, daemon=True).start()
        while True:
            item = q.get()
            if item is None:
                break
            yield f"data: {json.dumps(item, default=str)}\n\n"
        yield "data: {\"type\": \"done\"}\n\n"

    async def async_stream():
        # Bridge the blocking sync generator off the event loop.
        loop = asyncio.get_event_loop()
        gen = stream()

        def _next():
            try:
                return next(gen)
            except StopIteration:
                return None

        while True:
            chunk = await loop.run_in_executor(None, _next)
            if chunk is None:
                break
            yield chunk

    return StreamingResponse(async_stream(), media_type="text/event-stream")


@app.get("/api/ego")
def ego(account: str, depth: int = 2, direction: str = "both",
        since: str | None = None, until: str | None = None):
    """Aggregated ego-subgraph around an account (see db.ego_network)."""
    if not account:
        raise HTTPException(400, "account is required")
    conn = db.ensure_db()
    result = db.ego_network(conn, account, depth=depth, direction=direction,
                            since=since, until=until)
    if not result["nodes"]:
        raise HTTPException(404, f"no movements for account {account}")
    return result
