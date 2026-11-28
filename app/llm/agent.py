"""Tool-calling investigation agent. Yields event dicts so the UI can render
tool calls as streamed "evidence" cards."""
from __future__ import annotations

import json
import sqlite3
from typing import Generator

from openai import OpenAI

from .prompts import INVESTIGATOR_SYSTEM, SAR_INSTRUCTIONS
from . import tools

MODEL = "gpt-4o-mini"
MAX_ITERATIONS = 16  # multi-account alerts (chains, scatters) need >10 rounds

Event = dict


def run(
    messages: list[dict],
    conn: sqlite3.Connection,
    alert_id: str | None = None,
    sar: bool = False,
    api_key: str | None = None,
) -> Generator[Event, None, None]:
    """Yield events: {'type': 'tool_call'|'tool_result'|'text'|'error', ...}.

    `messages` is the chat history in OpenAI format (without system prompt).
    """
    client = OpenAI(api_key=api_key)

    system = INVESTIGATOR_SYSTEM
    if alert_id:
        system += f"\n\nThe user is currently viewing alert {alert_id}. Default to investigating it unless they ask otherwise."
    if sar:
        system += "\n\n" + SAR_INSTRUCTIONS

    convo = [{"role": "system", "content": system}, *messages]

    for _ in range(MAX_ITERATIONS):
        try:
            resp = client.chat.completions.create(
                model=MODEL,
                messages=convo,
                tools=tools.TOOL_DEFS,
            )
        except Exception as e:
            yield {"type": "error", "text": str(e)}
            return

        msg = resp.choices[0].message
        convo.append(msg.model_dump(exclude_unset=True))

        if msg.tool_calls:
            for tc in msg.tool_calls:
                name = tc.function.name
                try:
                    args = json.loads(tc.function.arguments or "{}")
                except json.JSONDecodeError:
                    args = {}
                yield {"type": "tool_call", "name": name, "args": args}

                result = tools.dispatch(conn, name, args)
                yield {
                    "type": "tool_result",
                    "name": name,
                    "args": args,
                    "result": result,
                }
                convo.append({"role": "tool", "tool_call_id": tc.id, "content": result})
            continue

        if msg.content:
            yield {"type": "text", "text": msg.content}
        return

    yield {"type": "error", "text": "investigation hit the iteration limit"}
