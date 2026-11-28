"""Shared sidebar chat: lets the user question the investigator agent about the
dataset or the currently selected alert, with tool calls rendered as evidence cards."""
from __future__ import annotations

import json
import os

import streamlit as st
from pathlib import Path
from dotenv import load_dotenv

from db import ensure_db
from llm.agent import run as run_agent

load_dotenv(Path(__file__).resolve().parent.parent / ".env")


def _summarize_result(result_json: str, limit: int = 600) -> str:
    try:
        data = json.loads(result_json)
    except json.JSONDecodeError:
        return result_json[:limit]
    for key in ("movements", "evidence_movements", "alerts", "accounts", "rows"):
        if key in data and isinstance(data[key], list):
            data[key] = f"{len(data[key])} linhas"
    text = json.dumps(data, default=str)
    return text if len(text) <= limit else text[:limit] + "…"


def _render_message(msg: dict) -> None:
    if msg["role"] == "user":
        with st.chat_message("user"):
            st.markdown(msg["content"])
    else:
        with st.chat_message("assistant"):
            for ev in msg.get("events", []):
                if ev["type"] == "tool_call":
                    with st.expander(f"🔎 {ev['name']}({_fmt_args(ev['args'])})"):
                        st.json(ev["args"])
                elif ev["type"] == "tool_result":
                    with st.expander(f"📄 {ev['name']} resultado"):
                        st.code(_summarize_result(ev["result"]), language="json")
                elif ev["type"] == "error":
                    st.error(ev["text"])
            st.markdown(msg["content"])


def _fmt_args(args: dict) -> str:
    return ", ".join(f"{k}={v!r}" for k, v in args.items())


def render_sidebar_chat(alert_id: str | None = None) -> None:
    """Call at the end of every page to attach the investigation chat."""
    with st.sidebar:
        st.header("💬 Investigar")
        if alert_id:
            st.caption(f"Escopo: alerta `{alert_id}`")
        else:
            st.caption("Pergunte qualquer coisa sobre o dataset ou os alertas.")

        api_key = os.environ.get("OPENAI_API_KEY")
        if not api_key:
            st.warning("Defina `OPENAI_API_KEY` no `.env` para ativar o investigador.")
            return

        key = f"chat_{alert_id or 'global'}"
        if key not in st.session_state:
            st.session_state[key] = []

        history = st.session_state[key]
        for msg in history:
            _render_message(msg)

        prompt = st.chat_input("Pergunte ao investigador…", key=f"{key}_input")
        if not prompt:
            return

        history.append({"role": "user", "content": prompt})
        with st.chat_message("user"):
            st.markdown(prompt)

        conn = ensure_db()
        api_messages = [
            {"role": m["role"], "content": m["content"]}
            for m in history
            if m["role"] in ("user", "assistant")
        ]

        events: list[dict] = []
        reply_text = ""
        with st.chat_message("assistant"):
            for ev in run_agent(api_messages, conn, alert_id=alert_id, api_key=api_key):
                events.append(ev)
                if ev["type"] == "tool_call":
                    with st.expander(f"🔎 {ev['name']}({_fmt_args(ev['args'])})"):
                        st.json(ev["args"])
                elif ev["type"] == "tool_result":
                    with st.expander(f"📄 {ev['name']} resultado"):
                        st.code(_summarize_result(ev["result"]), language="json")
                elif ev["type"] == "error":
                    st.error(ev["text"])
                elif ev["type"] == "text":
                    reply_text += ev["text"]
                    st.markdown(reply_text)

        history.append({"role": "assistant", "content": reply_text, "events": events})
        st.session_state[key] = history
