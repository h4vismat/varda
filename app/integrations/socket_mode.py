"""Slack Socket Mode listener — receives @Varda mentions over a WebSocket,
no public URL needed. Runs on a daemon thread; restartable when settings change.

Requires the `websocket-client` package and two Slack tokens in settings:
slack_app_token (xapp-, connections:write scope) opens the socket and
slack_bot_token (xoxb-, chat:write) posts the replies.
"""
from __future__ import annotations

import json
import threading
import time

try:
    from app import appdb
    from app.integrations import mentions, notify
    from app.integrations import settings as integ
except ImportError:  # running with app/ itself on sys.path (uvicorn api:app)
    import appdb
    from integrations import mentions, notify
    from integrations import settings as integ

_state = {"thread": None, "stop": threading.Event(), "tokens": None,
          "error": None}
_seen_events: set[str] = set()
_seen_lock = threading.Lock()
MAX_SEEN = 500


def _dedupe(event_id: str) -> bool:
    """True if this event was already processed (Slack retries deliveries)."""
    with _seen_lock:
        if event_id in _seen_events:
            return True
        _seen_events.add(event_id)
        if len(_seen_events) > MAX_SEEN:
            _seen_events.clear()
        return False


def _dispatch_event(event: dict, settings: dict[str, str],
                    team_id: str | None = None) -> None:
    """Accept channel @mentions and direct messages to the bot.
    DMs arrive as message events with channel_type=im (no <@bot> tag needed).
    team_id picks the workspace install whose bot token answers."""
    is_mention = event.get("type") == "app_mention"
    is_dm = (event.get("type") == "message"
             and event.get("channel_type") == "im"
             and not event.get("bot_id"))  # ignore our own replies
    if (not (is_mention or is_dm)) or event.get("subtype"):
        return
    text = event.get("text") or ""
    channel = event.get("channel")
    if _dedupe(event.get("event_ts", "")):
        return
    try:
        result = mentions.handle_mention(
            "slack", text,
            requester={
                "user": event.get("user"),
                "channel": channel,
                "deliver_to": {"kind": "slack", "channel": channel,
                               "team_id": team_id},
            },
        )
        posted = notify.slack_post_message(
            settings, result["reply"], channel=channel, team_id=team_id)
        if not posted.get("ok"):
            print(f"[slack] post_message failed — {posted.get('error')}",
                  flush=True)
    except Exception as e:  # noqa: BLE001 - reply with the failure, keep listening
        notify.slack_post_message(
            settings, f"⚠️ Varda falhou ao iniciar a investigação: {e}",
            channel=channel, team_id=team_id)


def _socket_loop(app_token: str, stop: threading.Event) -> None:
    import websocket  # websocket-client; imported lazily (optional dep)

    while not stop.is_set():
        url, err = notify.slack_open_socket_url(app_token)
        if not url:
            _state["error"] = f"apps.connections.open: {err}"
            print(f"[slack] socket mode: apps.connections.open failed — {err}",
                  flush=True)
            time.sleep(10)
            continue
        _state["error"] = None
        try:
            ws = websocket.create_connection(url, timeout=30)
        except Exception as e:
            _state["error"] = f"websocket connect: {e}"
            print(f"[slack] socket mode: connect failed — {e}", flush=True)
            time.sleep(10)
            continue
        _state["error"] = None
        try:
            while not stop.is_set():
                try:
                    raw = ws.recv()
                except Exception as e:
                    _state["error"] = f"websocket recv: {e}"
                    break  # reconnect
                if not raw:
                    continue
                try:
                    envelope = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if envelope.get("envelope_id"):
                    ws.send(json.dumps({"envelope_id": envelope["envelope_id"]}))
                if envelope.get("type") != "events_api":
                    continue
                payload = envelope.get("payload") or {}
                event = payload.get("event") or {}
                team_id = payload.get("team_id")  # which workspace installed us
                conn = appdb.ensure_app_db()
                settings = appdb.all_settings(conn)
                conn.close()
                threading.Thread(
                    target=_dispatch_event, args=(event, settings, team_id),
                    daemon=True,
                ).start()
        finally:
            try:
                ws.close()
            except Exception:
                pass
        time.sleep(3)


def ensure_running() -> bool:
    """Start or restart the socket-mode listener to match current settings.
    Returns True if a listener is (now) supposed to be running."""
    conn = appdb.ensure_app_db()
    settings = appdb.all_settings(conn)
    conn.close()

    app_token = settings.get("slack_app_token", "")
    enabled = integ.enabled(settings, "slack_enabled") and bool(app_token)
    desired = app_token if enabled else None

    running = _state["thread"] is not None and _state["thread"].is_alive()
    if running and _state["tokens"] == desired:
        return True
    # (re)start or stop
    _state["stop"].set()
    if running:
        _state["thread"].join(timeout=5)
    _state["stop"] = threading.Event()
    _state["thread"] = None
    _state["tokens"] = desired
    if desired:
        t = threading.Thread(
            target=_socket_loop, args=(desired, _state["stop"]), daemon=True,
            name="slack-socket-mode")
        t.start()
        _state["thread"] = t
    return bool(desired)


def status() -> dict:
    running = _state["thread"] is not None and _state["thread"].is_alive()
    return {"socket_mode_running": running,
            "socket_mode_error": _state["error"] if running else None}
