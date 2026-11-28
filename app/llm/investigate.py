"""Autonomous investigation runner: hypothesis-driven loop over the AML dataset.

Unlike `agent.py` (interactive chat), this runs a full persistent investigation:
the agent proposes hypotheses grounded in the classical AML typologies, tests
them with the read-only tools, marks each supported/refuted, then finalizes
with a verdict and a markdown report. Every step is persisted to
investigation_steps so the UI can render progress live.
"""
from __future__ import annotations

import json
from typing import Generator

from openai import OpenAI

try:
    from app import appdb, db
    from app.llm import tools
except ImportError:  # running with app/ itself on sys.path (uvicorn api:app)
    import appdb
    import db
    from llm import tools

MODEL = "gpt-4o-mini"
MAX_ITERATIONS = 24
# gpt-4o-mini caps at 128k tokens; ~4 chars/token leaves ~90k tokens of
# headroom once stubbed results are counted. Raw tool payloads stay
# persisted in investigation_steps — the model only loses the verbatim rows.
CONTEXT_BUDGET_CHARS = 360_000
CONTEXT_KEEP_TOOL_RESULTS = 6

Event = dict

INVESTIGATION_SYSTEM = """You are Varda, an autonomous AML (anti-money-laundering) investigator.
You run a persistent, hypothesis-driven investigation over bank transaction
data in SQLite. You are precise, evidence-driven, and concise.

Dataset context:
- ~400 parties / 440 accounts / ~20k movements (BRL, amounts in minor units = centavos).
- Alerts are flagged cases produced by deterministic detectors. Monitored patterns:
  fan_in, fan_out, circular_flow, rapid_pass_through, scatter_gather,
  multi_hop_chain, self_transfer.
- Known benign lookalikes in this data: payroll_batch (looks like fan_out) and
  retail_receipts (looks like fan_in) — always consider business-plausible
  explanations before escalating.

Method — ALWAYS follow this loop:
1. SCOPE: resolve the subject. If given account ids, pull account_summary for
   each. If given an alert id, pull get_alert. If the request is vague, use
   alert_queue / query_sql to find the most suspicious entities and say what
   you chose.
2. HYPOTHESES: call propose_hypothesis for 2-4 competing explanations — mix
   malicious typologies (mule account, smurfing, layering chain, pass-through,
   structuring, round-tripping) with benign ones (payroll, retail receipts,
   internal transfers) when plausible.
3. TEST: gather evidence with list_movements, trace_flow, get_party,
   account_summary, query_sql. Then call update_hypothesis with status
   supported|refuted|inconclusive and a short evidence summary citing specific
   movement_ids, account_ids, amounts and timestamps.
4. CONCLUDE: call finalize_investigation ONCE with:
   - verdict: escalate (evidence of laundering), dismiss (benign explanation),
     or inconclusive
   - summary: 2-4 sentence finding in pt-BR
   - report_md: a markdown investigation report in pt-BR with sections
     (Escopo, Hipóteses testadas, Evidências, Linha do tempo, Veredito,
     Ação recomendada). Cite movement_ids/account_ids.

Rules:
- ALWAYS ground claims in tool results. Never invent ids or amounts.
- Amounts are integer centavos; render as BRL (e.g. 9028 -> R$ 90.28).
- Write hypotheses, evidence, summary and the report in Brazilian Portuguese.
"""

INVESTIGATION_TOOL_DEFS = [
    {
        "type": "function",
        "function": {
            "name": "propose_hypothesis",
            "description": "Register a hypothesis about the entities under investigation "
            "(e.g. 'a_X is a mule account doing fan-in collection'). Propose 2-4 before testing.",
            "parameters": {
                "type": "object",
                "properties": {
                    "statement": {"type": "string", "description": "Hypothesis in pt-BR"},
                },
                "required": ["statement"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_hypothesis",
            "description": "Update a hypothesis after testing it: status supported|refuted|inconclusive "
            "plus an evidence summary citing movement_ids/accounts/amounts.",
            "parameters": {
                "type": "object",
                "properties": {
                    "hypothesis_id": {"type": "string"},
                    "status": {"type": "string", "enum": ["supported", "refuted", "inconclusive"]},
                    "evidence": {"type": "string", "description": "Evidence summary in pt-BR"},
                },
                "required": ["hypothesis_id", "status"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "register_accounts",
            "description": "Add account ids discovered during the investigation to its scope.",
            "parameters": {
                "type": "object",
                "properties": {
                    "account_ids": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["account_ids"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "finalize_investigation",
            "description": "Call ONCE at the very end. Persists the verdict, the summary, and the "
            "markdown report; completes the investigation.",
            "parameters": {
                "type": "object",
                "properties": {
                    "verdict": {"type": "string", "enum": ["escalate", "dismiss", "inconclusive"]},
                    "summary": {"type": "string", "description": "Short finding in pt-BR"},
                    "report_md": {"type": "string", "description": "Full markdown report in pt-BR"},
                },
                "required": ["verdict", "summary", "report_md"],
            },
        },
    },
]

ALL_TOOL_DEFS = tools.TOOL_DEFS + INVESTIGATION_TOOL_DEFS


def _dispatch(app_conn, data_conn, inv_id: str, name: str, args: dict) -> str:
    """Route tool calls: investigation tools write to the app DB, read tools
    go through the shared dispatch on the analytics DB."""
    try:
        if name == "propose_hypothesis":
            statement = str(args.get("statement") or "").strip()
            if not statement:
                result = {"error": "statement is required"}
            else:
                hyp_id = appdb.add_hypothesis(app_conn, inv_id, statement)
                result = {"hypothesis_id": hyp_id, "status": "proposed"}
            app_conn.commit()
        elif name == "update_hypothesis":
            status = args.get("status")
            if status not in ("supported", "refuted", "inconclusive"):
                result = {"error": "status must be supported|refuted|inconclusive"}
            elif not appdb.update_hypothesis(
                app_conn, str(args.get("hypothesis_id") or ""), status,
                evidence=args.get("evidence"),
            ):
                result = {"error": "unknown hypothesis_id"}
            else:
                result = {"hypothesis_id": args.get("hypothesis_id"), "status": status}
            app_conn.commit()
        elif name == "register_accounts":
            ids = [str(a) for a in args.get("account_ids") or []]
            appdb.add_investigation_accounts(app_conn, inv_id, ids)
            app_conn.commit()
            result = {"registered": ids}
        elif name == "finalize_investigation":
            verdict = args.get("verdict")
            if verdict not in ("escalate", "dismiss", "inconclusive"):
                result = {"error": "verdict must be escalate|dismiss|inconclusive"}
            else:
                report_md = str(args.get("report_md") or "").strip()
                report_id = None
                if report_md:
                    report_id = appdb.add_report(app_conn, inv_id, report_md)
                appdb.update_investigation(
                    app_conn, inv_id,
                    verdict=verdict, summary=args.get("summary"), status="completed",
                )
                app_conn.commit()
                result = {"verdict": verdict, "report_id": report_id, "persisted": True}
        else:
            return tools.dispatch(data_conn, name, args)
    except Exception as e:  # surface tool errors to the model, don't crash the loop
        result = {"error": str(e)}
    return json.dumps(result, default=str)


def _compact_convo(convo: list[dict]) -> None:
    """Stub out the oldest tool results once the conversation exceeds
    CONTEXT_BUDGET_CHARS. Tool-call pairing is preserved (stub messages keep
    their tool_call_id); the newest results stay verbatim so the model can
    cite movement_ids in evidence."""
    total = sum(
        len(m["content"]) for m in convo
        if isinstance(m.get("content"), str))
    if total <= CONTEXT_BUDGET_CHARS:
        return
    tool_msgs = [m for m in convo if m.get("role") == "tool"]
    for m in tool_msgs[: len(tool_msgs) - CONTEXT_KEEP_TOOL_RESULTS]:
        if total <= CONTEXT_BUDGET_CHARS:
            break
        old = len(m["content"])
        m["content"] = (
            f"<result elided — {old} chars; full payload persisted "
            "in investigation_steps>")
        total -= old


def _scope_message(inv: dict, accounts: list[str]) -> str:
    lines = [f"Investigation {inv['investigation_id']}: {inv['title']}"]
    if inv.get("subject"):
        lines.append(f"Pedido: {inv['subject']}")
    if inv.get("alert_id"):
        lines.append(f"Alerta relacionado: {inv['alert_id']}")
    if accounts:
        lines.append("Contas em escopo: " + ", ".join(accounts))
    else:
        lines.append("Nenhuma conta em escopo — descubra o alvo a partir do pedido.")
    lines.append("Siga o método: escopo → hipóteses → teste → conclusão.")
    return "\n".join(lines)


def run_investigation(
    investigation_id: str,
    api_key: str | None = None,
) -> Generator[Event, None, None]:
    """Drive one investigation to completion. Yields the same event types as
    agent.run plus {'type': 'hypothesis'} events; every event is also persisted
    as an investigation step so progress survives reloads.

    Opens its own DB connections — safe to call from a background thread.
    """
    app_conn = appdb.ensure_app_db()
    data_conn = None
    try:
        inv = appdb.get_investigation(app_conn, investigation_id)
        if inv is None:
            yield {"type": "error", "text": f"no investigation {investigation_id}"}
            return
        # the investigation is pinned to the data source chosen at creation —
        # every tool query runs against that DB, even if the user switches later
        data_conn = db.ensure_db(
            dataset=inv.get("dataset"), user_id=inv.get("user_id"))
        accounts = appdb.investigation_accounts(app_conn, investigation_id)
        appdb.update_investigation(app_conn, investigation_id, status="running", error=None)
        appdb.add_step(app_conn, investigation_id, "note", name="start",
                       payload={"subject": inv.get("subject"), "accounts": accounts})
        app_conn.commit()

        client = OpenAI(api_key=api_key)
        convo = [
            {"role": "system", "content": INVESTIGATION_SYSTEM},
            {"role": "user", "content": _scope_message(inv, accounts)},
        ]

        for _ in range(MAX_ITERATIONS):
            _compact_convo(convo)
            try:
                resp = client.chat.completions.create(
                    model=MODEL, messages=convo, tools=ALL_TOOL_DEFS,
                )
            except Exception as e:
                appdb.add_step(app_conn, investigation_id, "error", payload=str(e))
                appdb.update_investigation(
                    app_conn, investigation_id, status="failed", error=str(e))
                app_conn.commit()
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
                    appdb.add_step(app_conn, investigation_id, "tool_call",
                                   name=name, payload=args)
                    app_conn.commit()
                    yield {"type": "tool_call", "name": name, "args": args}

                    result = _dispatch(app_conn, data_conn, investigation_id, name, args)
                    kind = "tool_result"
                    if name in ("propose_hypothesis", "update_hypothesis"):
                        kind = "hypothesis"
                    elif name == "finalize_investigation":
                        kind = "verdict"
                    appdb.add_step(app_conn, investigation_id, kind,
                                   name=name, payload={"args": args, "result": result})
                    app_conn.commit()
                    yield {"type": "tool_result", "name": name, "args": args, "result": result}
                    convo.append({"role": "tool", "tool_call_id": tc.id, "content": result})

                # stop after finalize: investigation is done
                inv = appdb.get_investigation(app_conn, investigation_id)
                if inv and inv["status"] == "completed":
                    yield {"type": "done"}
                    return
                continue

            if msg.content:
                appdb.add_step(app_conn, investigation_id, "note",
                               name="agent", payload=msg.content)
                app_conn.commit()
                yield {"type": "text", "text": msg.content}
            # model stopped without finalizing — nudge it back into the loop
            convo.append({
                "role": "user",
                "content": "Se já concluiu a análise, chame finalize_investigation agora "
                           "com o veredito e o report_md. Caso contrário, continue testando "
                           "as hipóteses com as ferramentas.",
            })
            continue

        appdb.update_investigation(
            app_conn, investigation_id, status="failed",
            error="investigation hit the iteration limit")
        app_conn.commit()
        yield {"type": "error", "text": "investigation hit the iteration limit"}
    finally:
        app_conn.close()
        if data_conn is not None:
            data_conn.close()


def run_in_background(investigation_id: str, api_key: str | None = None,
                      on_complete=None) -> None:
    """Run an investigation on a daemon thread. `on_complete(inv_id)` is called
    after the run finishes (any status) — used for auto-delivery of reports."""
    import threading

    def _runner():
        try:
            for _ in run_investigation(investigation_id, api_key=api_key):
                pass
        except Exception as e:  # last-resort: mark failed, never die silently
            try:
                conn = appdb.ensure_app_db()
                appdb.update_investigation(
                    conn, investigation_id, status="failed", error=str(e))
                conn.commit()
                conn.close()
            except Exception:
                pass
        finally:
            if on_complete:
                try:
                    on_complete(investigation_id)
                except Exception:
                    pass

    threading.Thread(target=_runner, daemon=True).start()
