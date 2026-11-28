"""Inbound mention handling shared by Slack, Teams and the local simulator.

`handle_mention` parses the request text for entity ids (accounts, alerts,
parties), plus optional scheduling ("a cada 24 horas", "every day"),
channel ("via gmail") and cancellation ("pare de investigar") intents.
One-shot requests create an investigation immediately; recurring requests
create a schedule (the first run fires right away) and a background
scheduler repeats it. When a run finishes, the report is auto-delivered
to the originating channel — or wherever the request asked for.
"""
from __future__ import annotations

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
    r"(gmail|e-?mails?|resend|slack|teams|simulad[oa])\b", re.IGNORECASE)
CHANNEL_MAP = {"gmail": "gmail", "resend": "resend", "slack": "slack", "teams": "teams"}
CANCEL_RE = re.compile(r"\b(cancelar|cancele|cancel|pare|parar|stop|encerrar)\b", re.IGNORECASE)

MIN_INTERVAL_SECONDS = 60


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
    if tok.startswith("e-") or tok.startswith("email") or tok.startswith("mail"):
        return "gmail"
    if tok.startswith("simulad"):
        return "simulated"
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


def parse_request(text: str) -> dict:
    """Pull entity ids, scheduling intent, channel and a cleaned subject out
    of a mention/request body."""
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
        "accounts": list(dict.fromkeys(accounts)),
        "alerts": list(dict.fromkeys(alerts)),
        "parties": list(dict.fromkeys(parties)),
        "subject": subject,
        "interval_seconds": _parse_interval(text or ""),
        "channel": _parse_channel(text or ""),
        "email": email.group(0) if email else None,
        "cancel": bool(CANCEL_RE.search(text or "")),
    }


def _alert_accounts(data_conn, alert_id: str) -> list[str]:
    """Seed investigation scope from an alert: hub + involved accounts."""
    ids = {r["account_id"] for r in db.alert_accounts(data_conn, alert_id)}
    alert = db.get_alert(data_conn, alert_id)
    if alert and alert.get("primary_account_id"):
        ids.add(alert["primary_account_id"])
    return sorted(ids)


def _deliver_to(channel: str, target: str | None) -> dict:
    """Normalized delivery target carried on the investigation's requester,
    consumed by _auto_deliver when the run finishes."""
    deliver_to = {"kind": channel, "target": target}
    if channel == "slack":
        deliver_to["channel"] = target
    elif channel == "teams":
        deliver_to["webhook"] = target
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
        kind = target.get("kind") or (source if source in ("slack", "teams") else "simulated")

        if kind == "slack" and integ.enabled(settings, "slack_enabled"):
            notify.slack_post_message(
                settings, headline, channel=target.get("channel"))
            notify.deliver_report(conn, report, "slack",
                                  target=target.get("channel"))
        elif kind == "teams" and integ.enabled(settings, "teams_enabled"):
            notify.teams_post_message(settings, f"**{headline}**",
                                      webhook_url=target.get("webhook"))
            notify.deliver_report(conn, report, "teams",
                                  target=target.get("webhook"))
        elif kind in ("gmail", "resend"):
            notify.deliver_report(conn, report, kind,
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
) -> str:
    """Create an investigation and run the agent in the background.
    Returns the investigation_id. Used by the API, mentions and the scheduler."""
    app_conn = appdb.ensure_app_db()
    data_conn = db.ensure_db()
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
            schedule_id=schedule_id,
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
    requester["deliver_to"] = _deliver_to(sched["channel"], sched.get("target"))
    return start_investigation(
        subject=sched.get("subject") or f"Monitoramento recorrente {sched['schedule_id']}",
        account_ids=sched.get("account_ids") or None,
        alert_id=sched.get("alert_id"),
        source=sched.get("source") or "simulated",
        requester=requester,
        schedule_id=sched["schedule_id"],
    )


def _resolve_schedule_target(channel: str, parsed: dict, source: str,
                             requester: dict, settings: dict) -> str | None:
    """Where reports for a recurring schedule go: origin channel for
    slack/teams, an e-mail for gmail/resend (explicit address > slack
    profile > the channel's `*_to` setting)."""
    if channel == "slack":
        return (requester.get("deliver_to") or {}).get("channel") or requester.get("channel")
    if channel == "teams":
        return None  # uses teams_incoming_webhook from settings
    if channel in ("gmail", "resend"):
        if parsed.get("email"):
            return parsed["email"]
        if source == "slack" and requester.get("user"):
            email = notify.slack_user_email(settings, requester["user"])
            if email:
                return email
        return settings.get(f"{channel}_to") or None
    return None


def _handle_cancel(parsed: dict, requester: dict) -> dict:
    """Disable matching schedules. Filters by entity ids when present,
    otherwise by the requesting user."""
    conn = appdb.ensure_app_db()
    try:
        scheds = [s for s in appdb.list_schedules(conn) if s["enabled"]]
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


def handle_mention(source: str, text: str, requester: dict | None = None) -> dict:
    """Entry point for @Varda mentions. Returns an immediate ack reply plus
    the created investigation id (and schedule id for recurring requests)."""
    requester = dict(requester or {})
    parsed = parse_request(text)

    if parsed["cancel"]:
        return _handle_cancel(parsed, requester)

    scope = ", ".join(parsed["accounts"] + parsed["alerts"]) or "descoberta automática"

    if parsed["interval_seconds"]:
        conn = appdb.ensure_app_db()
        settings = appdb.all_settings(conn)
        conn.close()
        channel = parsed["channel"] or (source if source in ("slack", "teams") else "simulated")
        # "via e-mail/gmail" upgrades to Resend when it's the configured mailer
        if channel == "gmail" and settings.get("resend_api_key") and not (
                settings.get("gmail_user") and settings.get("gmail_app_password")):
            channel = "resend"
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
        if channel in ("gmail", "resend") and not target:
            hint = f" ⚠️ Sem destinatário — configure `{channel}_to` em Configurações."
        return {
            "reply": (
                f"⏱️ Monitoramento recorrente `{sched_id}` agendado: {scope}, "
                f"a cada {human_interval(interval)} via {channel}"
                f"{f' ({target})' if target else ''}. "
                f"Primeira investigação `{inv_id}` já está rodando — relatório sai em seguida. "
                "Para cancelar: 'pare de investigar' ou a tela Investigações."
            ) + hint,
            "investigation_id": inv_id,
            "schedule_id": sched_id,
        }

    inv_id = start_investigation(
        subject=parsed["subject"] or text,
        account_ids=parsed["accounts"],
        alert_id=parsed["alerts"][0] if parsed["alerts"] else None,
        source=source,
        requester=requester,
    )
    reply = (
        f"🔎 Investigação `{inv_id}` iniciada (escopo: {scope}). "
        "Vou formular hipóteses, testar as evidências e retorno com o relatório."
    )
    conn = appdb.ensure_app_db()
    if appdb.get_investigation(conn, inv_id)["status"] == "failed":
        reply = f"⚠️ Investigação `{inv_id}` criada mas não pode rodar: OPENAI_API_KEY não configurada."
    conn.close()
    return {"reply": reply, "investigation_id": inv_id}
