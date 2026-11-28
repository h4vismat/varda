"""Inbound mention handling shared by Slack and the local simulator.

`handle_mention` parses the request text for entity ids (accounts, alerts,
parties), plus optional scheduling ("a cada 24 horas", "every day"),
channel ("via resend") and cancellation ("pare de investigar") intents.
One-shot requests create an investigation immediately; recurring requests
create a schedule (the first run fires right away) and a background
scheduler repeats it. When a run finishes, the report is auto-delivered
to the originating channel — or wherever the request asked for.
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta, timezone

try:
    from app import appdb, db
    from app.llm import investigate
    from app.integrations import notify
    from app.integrations import settings as integ
except ImportError:  # running with app/ itself on sys.path (uvicorn api:app)
    import appdb
    import db
    from llm import investigate
    from integrations import notify
    from integrations import settings as integ

# entity ids look like a_<hex> / al_<hex> / p_<hex> / m_<hex>
ID_RE = re.compile(r"\b(al|a|p|m)_[0-9a-f]{8,}\b")
MENTION_RE = re.compile(r"<@[A-Z0-9]+>|<at>.*?</at>", re.IGNORECASE)
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")

INTERVAL_RE = re.compile(
    r"(?:a\s+cada|cada|every|each|de)\s+(\d+(?:[.,]\d+)?)\s*"
    r"(segundos?|seconds?|secs?|minutos?|minutes?|mins?|"
    r"horas?|hours?|hrs?|dias?|days?|semanas?|weeks?)\b",
    re.IGNORECASE,
)
UNIT_SECONDS = {
    "seg": 1, "sec": 1,
    "min": 60,
    "hor": 3600, "hr": 3600, "hour": 3600,
    "dia": 86400, "day": 86400,
    "semana": 604800, "week": 604800,
}
KEYWORD_INTERVALS = [
    (re.compile(r"\b(diariamente|todo\s+dia|todos\s+os\s+dias|daily|every\s+day)\b", re.I), 86400),
    (re.compile(r"\b(a\s+cada\s+hora|de\s+hora\s+em\s+hora|hourly|every\s+hour)\b", re.I), 3600),
    (re.compile(r"\b(semanalmente|toda\s+semana|weekly|every\s+week)\b", re.I), 604800),
]
CHANNEL_RE = re.compile(
    r"\b(?:via|por|through|pelo|pela|no|na|para\s+o|para\s+a)\s+"
    r"(gmail|e-?mails?|resend|slack|simulad[oa])\b", re.IGNORECASE)
CHANNEL_MAP = {"slack": "slack"}
CANCEL_RE = re.compile(r"\b(cancelar|cancele|cancel|pare|parar|stop|encerrar)\b", re.IGNORECASE)

MIN_INTERVAL_SECONDS = 60
PARSE_MODEL = "gpt-4o-mini"
VALID_CHANNELS = {"slack", "resend", "simulated"}

PARSE_PROMPT = (
    "You extract intent from messages sent to Varda, an AML investigation agent. "
    "Reply with JSON only, schema:\n"
    '{"accounts": [...], "alerts": [...], "parties": [...], "subject": "...", '
    '"interval_seconds": <int|null>, '
    '"channel": <"slack"|"resend"|"simulated"|null>, '
    '"email": <string|null>, "cancel": <bool>}\n'
    "Rules: entity ids are tokens like a_..., al_..., p_... (a_=account, al_=alert, "
    "p_=party) — copy them exactly and never invent. interval_seconds: recurrence "
    "in seconds ('every 24 hours'/'a cada 24 horas' -> 86400, 'daily'/'diariamente' "
    "-> 86400, 'hourly' -> 3600, 'weekly' -> 604800), null for one-shot requests. "
    "channel: the delivery channel the user asked for — 'e-mail'/'gmail'/'resend' "
    "all mean resend; null if unspecified. email: recipient address if stated, "
    "else null. cancel: true only when the user asks to stop/cancel an existing "
    "monitor. subject: the investigation topic in the user's language, with bot "
    "mentions removed."
)


def _unit_seconds(unit: str) -> int:
    u = unit.lower()
    for prefix, secs in UNIT_SECONDS.items():
        if u.startswith(prefix):
            return secs
    return 3600


def _parse_interval(text: str) -> int | None:
    m = INTERVAL_RE.search(text)
    if m:
        n = float(m.group(1).replace(",", "."))
        return max(MIN_INTERVAL_SECONDS, int(n * _unit_seconds(m.group(2))))
    for rx, secs in KEYWORD_INTERVALS:
        if rx.search(text):
            return secs
    return None


def _parse_channel(text: str) -> str | None:
    m = CHANNEL_RE.search(text)
    if not m:
        return None
    tok = m.group(1).lower()
    if tok.startswith("simulad"):
        return "simulated"
    # gmail / e-mail / resend all resolve to the only mailer: resend
    if tok.startswith(("gmail", "e-", "email", "mail", "resend")):
        return "resend"
    return CHANNEL_MAP.get(tok)


def human_interval(seconds: int) -> str:
    if seconds % 604800 == 0:
        n = seconds // 604800
        return f"{n} semana" + ("s" if n > 1 else "")
    if seconds % 86400 == 0:
        n = seconds // 86400
        return f"{n} dia" + ("s" if n > 1 else "")
    if seconds % 3600 == 0:
        n = seconds // 3600
        return f"{n} h"
    if seconds % 60 == 0:
        return f"{seconds // 60} min"
    return f"{seconds} s"


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _parse_request_regex(text: str) -> dict:
    """Deterministic parser — handles the canonical phrasings, used as the
    fallback when the LLM parser is unavailable."""
    accounts, alerts, parties = [], [], []
    for m in ID_RE.finditer(text or ""):
        tok = m.group(0)
        if tok.startswith("al_"):
            alerts.append(tok)
        elif tok.startswith("a_"):
            accounts.append(tok)
        elif tok.startswith("p_"):
            parties.append(tok)
    subject = MENTION_RE.sub("", text or "").strip()
    email = EMAIL_RE.search(text or "")
    return {
        "accounts": accounts,
        "alerts": alerts,
        "parties": parties,
        "subject": subject,
        "interval_seconds": _parse_interval(text or ""),
        "channel": _parse_channel(text or ""),
        "email": email.group(0) if email else None,
        "cancel": bool(CANCEL_RE.search(text or "")),
    }


def _parse_request_llm(text: str) -> dict | None:
    """Structured extraction via the chat model. Returns None (caller falls
    back to the regex parser) on any failure — no key, timeout, bad JSON."""
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key or not (text or "").strip():
        return None
    try:
        from openai import OpenAI
        resp = OpenAI(api_key=api_key, timeout=15, max_retries=0).chat.completions.create(
            model=PARSE_MODEL,
            messages=[
                {"role": "system", "content": PARSE_PROMPT},
                {"role": "user", "content": text},
            ],
            response_format={"type": "json_object"},
            temperature=0,
        )
        parsed = json.loads(resp.choices[0].message.content or "")
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def _sanitize_channel(value) -> str | None:
    if not isinstance(value, str):
        return None
    tok = value.strip().lower()
    if tok.startswith(("gmail", "e-", "email", "mail", "resend")):
        return "resend"
    if tok.startswith("simulad"):
        return "simulated"
    return tok if tok in VALID_CHANNELS else None


def _sanitize_parsed(p: dict, text: str) -> dict:
    """Constrain a parser result (LLM or regex) to the valid space: ids must
    be well-shaped AND appear in the original text, interval is clamped,
    channel/email whitelisted. The LLM proposes; this decides."""
    accounts, alerts, parties = [], [], []
    raw_ids = []
    for key in ("accounts", "alerts", "parties", "entity_ids", "ids"):
        v = p.get(key)
        if isinstance(v, list):
            raw_ids += [t for t in v if isinstance(t, str)]
    for tok in raw_ids:
        tok = tok.strip()
        if not ID_RE.fullmatch(tok) or tok not in text:
            continue
        if tok.startswith("al_"):
            alerts.append(tok)
        elif tok.startswith("a_"):
            accounts.append(tok)
        elif tok.startswith("p_"):
            parties.append(tok)

    interval = p.get("interval_seconds")
    try:
        interval = int(interval) if interval is not None else None
    except (TypeError, ValueError):
        interval = None
    if interval is not None:
        interval = max(MIN_INTERVAL_SECONDS, interval)

    email = p.get("email")
    if not isinstance(email, str) or not EMAIL_RE.fullmatch(email.strip()) \
            or email.strip() not in text:
        email = None

    subject = p.get("subject")
    if not isinstance(subject, str) or not subject.strip():
        subject = MENTION_RE.sub("", text or "").strip()

    c = p.get("cancel")
    return {
        "accounts": list(dict.fromkeys(accounts)),
        "alerts": list(dict.fromkeys(alerts)),
        "parties": list(dict.fromkeys(parties)),
        "subject": subject.strip(),
        "interval_seconds": interval,
        "channel": _sanitize_channel(p.get("channel")),
        "email": email.strip() if email else None,
        "cancel": c is True or c == 1 or (isinstance(c, str) and c.lower() in
                                          ("true", "yes", "sim")),
    }


def parse_request(text: str) -> dict:
    """Pull entity ids, scheduling intent, channel and a cleaned subject out
    of a mention/request body. LLM-first; regex parser as fallback."""
    p = _parse_request_llm(text)
    if p is None:
        p = _parse_request_regex(text)
    return _sanitize_parsed(p, text or "")


def _alert_accounts(data_conn, alert_id: str) -> list[str]:
    """Seed investigation scope from an alert: hub + involved accounts."""
    ids = {r["account_id"] for r in db.alert_accounts(data_conn, alert_id)}
    alert = db.get_alert(data_conn, alert_id)
    if alert and alert.get("primary_account_id"):
        ids.add(alert["primary_account_id"])
    return sorted(ids)


def _deliver_to(channel: str, target: str | None,
                team_id: str | None = None) -> dict:
    """Normalized delivery target carried on the investigation's requester,
    consumed by _auto_deliver when the run finishes."""
    deliver_to = {"kind": channel, "target": target}
    if channel == "slack":
        deliver_to["channel"] = target
        if team_id:
            deliver_to["team_id"] = team_id
    return deliver_to


def _auto_deliver(investigation_id: str, source: str, target: dict | None) -> None:
    """Post the finished report back to where the request came from."""
    conn = appdb.ensure_app_db()
    try:
        inv = appdb.get_investigation(conn, investigation_id)
        if not inv or inv["status"] != "completed":
            return
        settings = appdb.all_settings(conn)
        reports = appdb.list_reports(conn, investigation_id)
        if not reports:
            return
        report = reports[-1]
        headline = (
            f"Investigação {investigation_id} concluída — veredito: *{inv['verdict']}*\n"
            f"{inv.get('summary') or ''}"
        )
        target = target or {}
        kind = target.get("kind") or (source if source == "slack" else "simulated")
        if kind == "gmail":
            kind = "resend"  # legacy channel name

        if kind == "slack" and integ.enabled(settings, "slack_enabled"):
            notify.slack_post_message(
                settings, headline, channel=target.get("channel"),
                team_id=target.get("team_id"))
            notify.deliver_report(conn, report, "slack",
                                  target=target.get("channel"),
                                  team_id=target.get("team_id"))
        elif kind == "resend":
            notify.deliver_report(conn, report, "resend",
                                  target=target.get("target"))
        else:
            # simulated/manual: log-only delivery so the flow is observable
            notify.deliver_report(conn, report, "simulated",
                                  target=target.get("target") or target.get("channel"))
        conn.commit()
    finally:
        conn.close()


def start_investigation(
    subject: str | None,
    account_ids: list[str] | None = None,
    alert_id: str | None = None,
    source: str = "manual",
    requester: dict | None = None,
    title: str | None = None,
    schedule_id: str | None = None,
    user_id: str | None = None,
    dataset: str | None = None,
) -> str:
    """Create an investigation and run the agent in the background.
    Returns the investigation_id. Used by the API, mentions and the scheduler.
    The data source is pinned at creation: `dataset` (a registry name) or the
    requesting user's chosen source — background runs query that DB."""
    app_conn = appdb.ensure_app_db()
    if dataset is None:
        dataset = db.dataset_for_user(app_conn, user_id)
    data_conn = db.ensure_db(dataset=dataset, user_id=user_id)
    try:
        accounts = list(account_ids or [])
        if alert_id and not accounts:
            accounts = _alert_accounts(data_conn, alert_id)
        if not title:
            if accounts:
                title = f"Investigação de {', '.join(accounts[:3])}" + (
                    f" +{len(accounts) - 3}" if len(accounts) > 3 else "")
            elif alert_id:
                title = f"Investigação do alerta {alert_id}"
            else:
                title = (subject or "Investigação")[:80]
        inv_id = appdb.create_investigation(
            app_conn, title=title, subject=subject, trigger_source=source,
            requester=requester, alert_id=alert_id, account_ids=accounts,
            schedule_id=schedule_id, user_id=user_id, dataset=dataset,
        )
        app_conn.commit()
    finally:
        app_conn.close()
        data_conn.close()

    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        conn = appdb.ensure_app_db()
        appdb.update_investigation(
            conn, inv_id, status="failed", error="OPENAI_API_KEY not configured")
        conn.commit()
        conn.close()
        return inv_id

    target = (requester or {}).get("deliver_to")
    investigate.run_in_background(
        inv_id, api_key=api_key,
        on_complete=lambda i: _auto_deliver(i, source, target))
    return inv_id


def start_scheduled_run(sched: dict) -> str:
    """Fire one investigation run for a recurring schedule."""
    requester = dict(sched.get("requester") or {})
    origin = requester.get("deliver_to") or {}  # workspace the schedule came from
    requester["deliver_to"] = _deliver_to(
        sched["channel"], sched.get("target"), team_id=origin.get("team_id"))
    return start_investigation(
        subject=sched.get("subject") or f"Monitoramento recorrente {sched['schedule_id']}",
        account_ids=sched.get("account_ids") or None,
        alert_id=sched.get("alert_id"),
        source=sched.get("source") or "simulated",
        requester=requester,
        schedule_id=sched["schedule_id"],
        user_id=sched.get("user_id"),
        dataset=sched.get("dataset"),
    )


def _resolve_schedule_target(channel: str, parsed: dict, source: str,
                             requester: dict, settings: dict) -> str | None:
    """Where reports for a recurring schedule go: origin channel for
    slack, an e-mail for gmail/resend (explicit address > slack
    profile > the channel's `*_to` setting)."""
    if channel == "slack":
        return (requester.get("deliver_to") or {}).get("channel") or requester.get("channel")
    if channel == "resend":
        if parsed.get("email"):
            return parsed["email"]
        if source == "slack" and requester.get("user"):
            email = notify.slack_user_email(
                settings, requester["user"],
                team_id=(requester.get("deliver_to") or {}).get("team_id"))
            if email:
                return email
        return settings.get("resend_to") or None
    return None


def _keep_known(conn, ids: list[str], getter) -> tuple[list[str], list[str]]:
    known, dropped = [], []
    for i in ids:
        (known if getter(conn, i) else dropped).append(i)
    return known, dropped


def _drop_unknown_entities(parsed: dict, user_id: str | None = None) -> list[str]:
    """Remove entity ids absent from the dataset — LLM hallucinations or
    typos. Returns the dropped ids so the ack can name them."""
    data_conn = db.ensure_db(user_id=user_id)
    try:
        dropped = []
        parsed["accounts"], d = _keep_known(
            data_conn, parsed["accounts"], db.account_summary)
        dropped += d
        parsed["alerts"], d = _keep_known(data_conn, parsed["alerts"], db.get_alert)
        dropped += d
        parsed["parties"], d = _keep_known(data_conn, parsed["parties"], db.get_party)
        dropped += d
        return dropped
    finally:
        data_conn.close()


def _handle_cancel(parsed: dict, requester: dict, user_id: str | None = None) -> dict:
    """Disable matching schedules. Filters by entity ids when present,
    otherwise by the requesting user."""
    conn = appdb.ensure_app_db()
    try:
        scheds = [s for s in appdb.list_schedules(conn) if s["enabled"]]
        if user_id:
            scheds = [s for s in scheds if s.get("user_id") == user_id]
        wanted = set(parsed["accounts"] + parsed["alerts"])
        if wanted:
            scheds = [s for s in scheds
                      if wanted & set(s.get("account_ids") or [])
                      or (s.get("alert_id") in wanted)]
        elif requester.get("user"):
            scheds = [s for s in scheds
                      if (s.get("requester") or {}).get("user") == requester["user"]]
        for s in scheds:
            appdb.update_schedule(conn, s["schedule_id"], enabled=0)
        conn.commit()
    finally:
        conn.close()
    if not scheds:
        return {"reply": "Não encontrei monitoramentos ativos para cancelar."}
    desc = ", ".join(
        f"`{s['schedule_id']}` ({', '.join(s.get('account_ids') or []) or s.get('alert_id') or s.get('subject') or '—'}, "
        f"a cada {human_interval(s['interval_seconds'])})"
        for s in scheds)
    return {"reply": f"🛑 {len(scheds)} monitoramento(s) cancelado(s): {desc}"}


def handle_mention(source: str, text: str, requester: dict | None = None,
                   user_id: str | None = None) -> dict:
    """Entry point for @Varda mentions. Returns an immediate ack reply plus
    the created investigation id (and schedule id for recurring requests).
    With user_id, everything is scoped to that user's data source."""
    requester = dict(requester or {})
    parsed = parse_request(text)
    dropped = _drop_unknown_entities(parsed, user_id=user_id)

    if parsed["cancel"]:
        return _handle_cancel(parsed, requester, user_id=user_id)

    if dropped and not (parsed["accounts"] or parsed["alerts"]):
        return {"reply": "Não encontrei nenhum destes ids na base: "
                         f"{', '.join(f'`{i}`' for i in dropped)}. "
                         "Confira os identificadores e tente de novo."}
    note = (f" ⚠️ Ids ignorados (não existem na base): "
            f"{', '.join(f'`{i}`' for i in dropped)}.") if dropped else ""

    scope = ", ".join(parsed["accounts"] + parsed["alerts"]) or "descoberta automática"

    if parsed["interval_seconds"]:
        conn = appdb.ensure_app_db()
        settings = appdb.all_settings(conn)
        conn.close()
        channel = parsed["channel"] or (source if source == "slack" else "simulated")
        target = _resolve_schedule_target(channel, parsed, source, requester, settings)
        now = datetime.now(timezone.utc)
        interval = parsed["interval_seconds"]

        conn = appdb.ensure_app_db()
        sched_id = appdb.create_schedule(
            conn,
            subject=parsed["subject"] or text,
            source=source,
            interval_seconds=interval,
            channel=channel,
            account_ids=parsed["accounts"],
            alert_id=parsed["alerts"][0] if parsed["alerts"] else None,
            target=target,
            requester=requester,
            next_run_at=_iso(now + timedelta(seconds=interval)),
            user_id=user_id,
            dataset=db.dataset_for_user(conn, user_id),
        )
        sched = appdb.get_schedule(conn, sched_id)
        appdb.update_schedule(conn, sched_id, last_run_at=_iso(now))
        conn.commit()
        conn.close()

        inv_id = start_scheduled_run(sched)
        conn = appdb.ensure_app_db()
        appdb.update_schedule(conn, sched_id, last_investigation_id=inv_id)
        conn.commit()
        if appdb.get_investigation(conn, inv_id)["status"] == "failed":
            conn.close()
            return {"reply": f"⚠️ Monitoramento `{sched_id}` criado mas a primeira "
                             "execução falhou: OPENAI_API_KEY não configurada.",
                    "investigation_id": inv_id, "schedule_id": sched_id}
        conn.close()
        hint = ""
        if channel == "resend" and not target:
            hint = " ⚠️ Sem destinatário — configure `resend_to` em Configurações."
        return {
            "reply": (
                f"⏱️ Monitoramento recorrente `{sched_id}` agendado: {scope}, "
                f"a cada {human_interval(interval)} via {channel}"
                f"{f' ({target})' if target else ''}. "
                f"Primeira investigação `{inv_id}` já está rodando — relatório sai em seguida. "
                "Para cancelar: 'pare de investigar' ou a tela Investigações."
            ) + hint + note,
            "investigation_id": inv_id,
            "schedule_id": sched_id,
        }

    inv_id = start_investigation(
        subject=parsed["subject"] or text,
        account_ids=parsed["accounts"],
        alert_id=parsed["alerts"][0] if parsed["alerts"] else None,
        source=source,
        requester=requester,
        user_id=user_id,
    )
    reply = (
        f"🔎 Investigação `{inv_id}` iniciada (escopo: {scope}). "
        "Vou formular hipóteses, testar as evidências e retorno com o relatório."
    ) + note
    conn = appdb.ensure_app_db()
    if appdb.get_investigation(conn, inv_id)["status"] == "failed":
        reply = f"⚠️ Investigação `{inv_id}` criada mas não pode rodar: OPENAI_API_KEY não configurada."
    conn.close()
    return {"reply": reply, "investigation_id": inv_id}
