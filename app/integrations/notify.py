"""Outbound delivery: post investigation reports to Slack or Resend —
or to the simulated channel (no external calls, payload logged).

Every attempt is recorded in delivery_log so the Settings screen can show
what went where.
"""
from __future__ import annotations

import hashlib
import hmac
import json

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


def _slack_install(team_id: str | None) -> dict | None:
    """Per-workspace install row (created by the "Add to Slack" OAuth flow)."""
    if not team_id:
        return None
    conn = appdb.ensure_app_db()
    try:
        return appdb.get_slack_installation(conn, team_id)
    finally:
        conn.close()


def slack_post_message(settings: dict[str, str], text: str,
                       channel: str | None = None,
                       team_id: str | None = None) -> dict:
    install = _slack_install(team_id)
    token = (install or {}).get("bot_token") or settings.get("slack_bot_token", "")
    channel = (channel or (install or {}).get("default_channel")
               or settings.get("slack_channel", ""))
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


def slack_user_email(settings: dict[str, str], user_id: str,
                     team_id: str | None = None) -> str | None:
    """Best-effort lookup of a Slack user's e-mail (needs users:read.email)."""
    install = _slack_install(team_id)
    token = (install or {}).get("bot_token") or settings.get("slack_bot_token", "")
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


def slack_open_socket_url(app_token: str) -> tuple[str | None, str | None]:
    """(url, None) on success; (None, error) on failure — the caller logs the
    error instead of silently retrying on a dead token."""
    try:
        resp = requests.post(
            f"{SLACK_API}/apps.connections.open",
            headers={"Authorization": f"Bearer {app_token}"},
            timeout=15,
        )
        data = resp.json()
        if data.get("ok"):
            return data.get("url"), None
        return None, data.get("error") or f"HTTP {resp.status_code}"
    except Exception as e:  # noqa: BLE001 - surfaced via socket_mode status
        return None, str(e)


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
        "from": settings.get("resend_from") or "Varda <investigacoes@varda.vilverin.com>",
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
                   target: str | None = None,
                   team_id: str | None = None) -> dict:
    """Send a report through one channel and log the outcome."""
    settings = _cfg(conn)
    inv = appdb.get_investigation(conn, report["investigation_id"])
    title = inv["title"] if inv else report["report_id"]
    body = report["body_md"]

    if channel == "slack":
        deliver_to = (((inv or {}).get("requester") or {}).get("deliver_to") or {})
        team_id = team_id or deliver_to.get("team_id")
        text = f"*Relatório — {title}*\n{_truncate_md(body, CHAT_LIMIT)}"
        result = slack_post_message(
            settings, text, channel=target or deliver_to.get("channel"),
            team_id=team_id)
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


def test_channel(conn, channel: str, team_id: str | None = None,
                 target: str | None = None) -> dict:
    """Send a canned test message through a real channel (simulated always ok)."""
    settings = _cfg(conn)
    if channel == "slack":
        result = slack_post_message(
            settings, "✅ Varda: integração Slack funcionando.",
            channel=target, team_id=team_id)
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
