"""Outbound delivery: post investigation reports to Slack, Teams, Gmail —
or to the simulated channel (no external calls, payload logged).

Every attempt is recorded in delivery_log so the Settings screen can show
what went where.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import smtplib
from email.message import EmailMessage

import requests

try:
    from app import appdb
    from app.integrations import settings as integ
except ImportError:  # running with app/ itself on sys.path (uvicorn api:app)
    import appdb
    from integrations import settings as integ

SLACK_API = "https://slack.com/api"
RESEND_API = "https://api.resend.com"
CHAT_LIMIT = 3500  # keep chat messages readable; full report lives in the console


def _cfg(conn) -> dict[str, str]:
    return appdb.all_settings(conn)


def _truncate_md(text: str, limit: int = 8000) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + "\n\n… *(relatório truncado — ver completo no console Varda)*"


# --- slack ---

def verify_slack_signature(secret: str, timestamp: str, body: bytes, signature: str) -> bool:
    """Validate X-Slack-Signature over `v0:{ts}:{body}` — Slack events endpoint."""
    if not secret or not timestamp or not signature:
        return False
    base = b"v0:" + timestamp.encode() + b":" + body
    digest = hmac.new(secret.encode(), base, hashlib.sha256).hexdigest()
    return hmac.compare_digest(f"v0={digest}", signature)


def slack_post_message(settings: dict[str, str], text: str,
                       channel: str | None = None) -> dict:
    token = settings.get("slack_bot_token", "")
    channel = channel or settings.get("slack_channel", "")
    if not token:
        return {"ok": False, "error": "slack_bot_token não configurado"}
    if not channel:
        return {"ok": False, "error": "nenhum canal Slack informado"}
    try:
        resp = requests.post(
            f"{SLACK_API}/chat.postMessage",
            headers={"Authorization": f"Bearer {token}"},
            json={"channel": channel, "text": text},
            timeout=15,
        )
        data = resp.json()
        if resp.ok and data.get("ok"):
            return {"ok": True, "channel": channel, "ts": data.get("ts")}
        return {"ok": False, "error": data.get("error") or f"HTTP {resp.status_code}"}
    except Exception as e:  # noqa: BLE001 - surfaced in delivery_log
        return {"ok": False, "error": str(e)}


def slack_user_email(settings: dict[str, str], user_id: str) -> str | None:
    """Best-effort lookup of a Slack user's e-mail (needs users:read.email)."""
    token = settings.get("slack_bot_token", "")
    if not token or not user_id:
        return None
    try:
        resp = requests.get(
            f"{SLACK_API}/users.info",
            headers={"Authorization": f"Bearer {token}"},
            params={"user": user_id},
            timeout=10,
        )
        data = resp.json()
        if data.get("ok"):
            return ((data.get("user") or {}).get("profile") or {}).get("email")
    except Exception:
        pass
    return None


def slack_open_socket_url(app_token: str) -> str | None:
    try:
        resp = requests.post(
            f"{SLACK_API}/apps.connections.open",
            headers={"Authorization": f"Bearer {app_token}"},
            timeout=15,
        )
        data = resp.json()
        return data.get("url") if data.get("ok") else None
    except Exception:
        return None


# --- teams ---

def verify_teams_hmac(secret: str, body: bytes, auth_header: str) -> bool:
    """Teams outgoing webhooks sign the raw body with a shared secret:
    Authorization: HMAC <base64(hmac-sha256(body, secret))>."""
    if not secret or not auth_header:
        return False
    expected = base64.b64encode(
        hmac.new(secret.encode(), body, hashlib.sha256).digest()
    ).decode()
    return hmac.compare_digest(auth_header.replace("HMAC ", ""), expected)


def teams_post_message(settings: dict[str, str], text: str,
                       webhook_url: str | None = None,
                       title: str = "Varda") -> dict:
    url = webhook_url or settings.get("teams_incoming_webhook", "")
    if not url:
        return {"ok": False, "error": "teams_incoming_webhook não configurado"}
    card = {
        "@type": "MessageCard",
        "@context": "https://schema.org/extensions",
        "themeColor": "2563EB",
        "summary": title,
        "title": title,
        "text": _truncate_md(text),
    }
    try:
        resp = requests.post(url, json=card, timeout=15)
        if resp.ok:
            return {"ok": True, "webhook": "configured"}
        return {"ok": False, "error": f"HTTP {resp.status_code}: {resp.text[:200]}"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)}


# --- gmail (smtp) ---

def gmail_send(settings: dict[str, str], subject: str, body_md: str,
               to: str | None = None) -> dict:
    user = settings.get("gmail_user", "")
    password = settings.get("gmail_app_password", "")
    to = to or settings.get("gmail_to", "")
    if not user or not password:
        return {"ok": False, "error": "gmail_user/gmail_app_password não configurados"}
    if not to:
        return {"ok": False, "error": "nenhum destinatário informado"}
    msg = EmailMessage()
    msg["From"] = settings.get("gmail_from") or user
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body_md)
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=20) as smtp:
            smtp.login(user, password)
            smtp.send_message(msg)
        return {"ok": True, "to": to}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)}


# --- resend (email api) ---

def resend_send(settings: dict[str, str], subject: str, body_md: str,
                to: str | None = None) -> dict:
    key = settings.get("resend_api_key", "")
    to = to or settings.get("resend_to", "")
    if not key:
        return {"ok": False, "error": "resend_api_key não configurado"}
    if not to:
        return {"ok": False, "error": "nenhum destinatário informado"}
    payload = {
        "from": settings.get("resend_from") or "Varda <onboarding@resend.dev>",
        "to": [to],
        "subject": subject,
        "text": body_md,
    }
    try:
        resp = requests.post(
            f"{RESEND_API}/emails",
            headers={"Authorization": f"Bearer {key}"},
            json=payload,
            timeout=15,
        )
        try:
            data = resp.json()
        except Exception:
            data = {}
        if resp.ok:
            return {"ok": True, "to": to, "id": data.get("id")}
        return {"ok": False, "error": data.get("message") or f"HTTP {resp.status_code}"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)}


# --- dispatch ---

def deliver_report(conn, report: dict, channel: str,
                   target: str | None = None) -> dict:
    """Send a report through one channel and log the outcome."""
    settings = _cfg(conn)
    inv = appdb.get_investigation(conn, report["investigation_id"])
    title = inv["title"] if inv else report["report_id"]
    body = report["body_md"]

    if channel == "slack":
        text = f"*Relatório — {title}*\n{_truncate_md(body, CHAT_LIMIT)}"
        result = slack_post_message(settings, text, channel=target)
    elif channel == "teams":
        result = teams_post_message(settings, f"**{title}**\n\n{body}",
                                    webhook_url=target, title=title)
    elif channel == "gmail":
        result = gmail_send(settings, f"[Varda] {title}", body, to=target)
    elif channel == "resend":
        result = resend_send(settings, f"[Varda] {title}", body, to=target)
    elif channel == "simulated":
        result = {"ok": True, "would_send": {"title": title, "body_len": len(body),
                                             "target": target}}
    else:
        result = {"ok": False, "error": f"canal desconhecido: {channel}"}

    status = "sent" if result.get("ok") else "failed"
    if channel == "simulated" and result.get("ok"):
        status = "simulated"
    appdb.log_delivery(
        conn,
        channel=channel, target=target,
        status=status,
        detail=json.dumps(result, default=str),
        report_id=report["report_id"],
        investigation_id=report["investigation_id"],
    )
    conn.commit()
    return {"status": status, **result}


def test_channel(conn, channel: str) -> dict:
    """Send a canned test message through a real channel (simulated always ok)."""
    settings = _cfg(conn)
    if channel == "slack":
        result = slack_post_message(settings, "✅ Varda: integração Slack funcionando.")
    elif channel == "teams":
        result = teams_post_message(settings, "✅ **Varda**: integração Teams funcionando.")
    elif channel == "gmail":
        result = gmail_send(settings, "[Varda] teste de integração",
                            "Este é um e-mail de teste do Varda.")
    elif channel == "resend":
        result = resend_send(settings, "[Varda] teste de integração",
                             "Este é um e-mail de teste do Varda.")
    elif channel == "simulated":
        result = {"ok": True, "would_send": {"text": "teste"}}
    else:
        result = {"ok": False, "error": f"canal desconhecido: {channel}"}

    status = "sent" if result.get("ok") else "failed"
    if channel == "simulated" and result.get("ok"):
        status = "simulated"
    appdb.log_delivery(conn, channel=channel, target=None, status=status,
                       detail=json.dumps({**result, "test": True}, default=str))
    conn.commit()
    return {"status": status, **result}
