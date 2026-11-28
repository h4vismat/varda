"""Inbound mention handling shared by Slack, Teams and the local simulator.

`handle_mention` parses the request text for entity ids (accounts, alerts,
parties), creates an investigation, kicks off the agent in the background and
returns an ack text to post back immediately. When the run finishes, the
report is auto-delivered to the originating channel (or the simulated log).
"""
from __future__ import annotations

import os
import re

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


def parse_request(text: str) -> dict:
    """Pull entity ids and a cleaned subject out of a mention/request body."""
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
    return {
        "accounts": list(dict.fromkeys(accounts)),
        "alerts": list(dict.fromkeys(alerts)),
        "parties": list(dict.fromkeys(parties)),
        "subject": subject,
    }


def _alert_accounts(data_conn, alert_id: str) -> list[str]:
    """Seed investigation scope from an alert: hub + involved accounts."""
    ids = {r["account_id"] for r in db.alert_accounts(data_conn, alert_id)}
    alert = db.get_alert(data_conn, alert_id)
    if alert and alert.get("primary_account_id"):
        ids.add(alert["primary_account_id"])
    return sorted(ids)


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

        if source == "slack" and integ.enabled(settings, "slack_enabled"):
            notify.slack_post_message(
                settings, headline, channel=target.get("channel"))
            notify.deliver_report(conn, report, "slack",
                                  target=target.get("channel"))
        elif source == "teams" and integ.enabled(settings, "teams_enabled"):
            notify.teams_post_message(settings, f"**{headline}**",
                                      webhook_url=target.get("webhook"))
            notify.deliver_report(conn, report, "teams",
                                  target=target.get("webhook"))
        else:
            # simulated/manual: log-only delivery so the flow is observable
            notify.deliver_report(conn, report, "simulated",
                                  target=(target or {}).get("channel"))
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
) -> str:
    """Create an investigation and run the agent in the background.
    Returns the investigation_id. Used by the API and by mentions."""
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


def handle_mention(source: str, text: str, requester: dict | None = None) -> dict:
    """Entry point for @Varda mentions. Returns an immediate ack reply plus
    the created investigation id."""
    requester = dict(requester or {})
    parsed = parse_request(text)
    inv_id = start_investigation(
        subject=parsed["subject"] or text,
        account_ids=parsed["accounts"],
        alert_id=parsed["alerts"][0] if parsed["alerts"] else None,
        source=source,
        requester=requester,
    )
    scope = ", ".join(parsed["accounts"] + parsed["alerts"]) or "descoberta automática"
    reply = (
        f"🔎 Investigação `{inv_id}` iniciada (escopo: {scope}). "
        "Vou formular hipóteses, testar as evidências e retorno com o relatório."
    )
    conn = appdb.ensure_app_db()
    if appdb.get_investigation(conn, inv_id)["status"] == "failed":
        reply = f"⚠️ Investigação `{inv_id}` criada mas não pode rodar: OPENAI_API_KEY não configurada."
    conn.close()
    return {"reply": reply, "investigation_id": inv_id}
