"""Slack OAuth ("Add to Slack") helpers + a ready-made app manifest.

Flow: Settings -> GET /api/oauth/slack/start -> slack.com consent screen ->
GET /api/oauth/slack/callback -> oauth.v2.access -> tokens into settings.

App-level credentials (client_id/secret) come from env or the settings row;
per-workspace credentials (bot token, team, default channel) land in the DB.
"""
from __future__ import annotations

import secrets
import urllib.parse

import requests

SLACK_AUTHORIZE = "https://slack.com/oauth/v2/authorize"
SLACK_OAUTH_ACCESS = "https://slack.com/api/oauth.v2.access"

SLACK_BOT_SCOPES = [
    "app_mentions:read",   # receive @Varda mentions via Events API
    "chat:write",          # post replies and reports
    "chat:write.public",   # post to channels the bot hasn't joined
    "im:history", "im:read", "im:write",  # DMs
    "users:read",          # users.info — requester profile lookup
    "users:read.email",    # resolve requester e-mail for resend delivery
    "incoming-webhook",    # pick a default report channel at install time
]


def resolve_base_url(request, settings: dict[str, str]) -> str:
    """Public base of the API — used for OAuth redirect + webhook docs.
    Prefers the configured/env value; falls back to the request URL and
    upgrades to https when the host isn't local (TLS ends at the proxy)."""
    url = (settings.get("base_url") or str(request.base_url)).rstrip("/")
    if url.startswith("http://") and "localhost" not in url and "127.0.0.1" not in url:
        url = "https://" + url[len("http://"):]
    return url


def slack_callback_url(base: str) -> str:
    return f"{base}/api/oauth/slack/callback"


def slack_authorize_url(client_id: str, base: str) -> tuple[str, str]:
    """(authorize URL, CSRF state) — store state, compare it on callback."""
    state = secrets.token_urlsafe(24)
    params = {
        "client_id": client_id,
        "scope": ",".join(SLACK_BOT_SCOPES),
        "redirect_uri": slack_callback_url(base),
        "state": state,
    }
    return f"{SLACK_AUTHORIZE}?{urllib.parse.urlencode(params)}", state


def slack_exchange_code(settings: dict[str, str], code: str, base: str) -> dict:
    """code -> {ok, access_token (xoxb-…), team{id,name}, incoming_webhook, …}"""
    resp = requests.post(
        SLACK_OAUTH_ACCESS,
        data={
            "client_id": settings.get("slack_client_id", ""),
            "client_secret": settings.get("slack_client_secret", ""),
            "code": code,
            "redirect_uri": slack_callback_url(base),
        },
        timeout=15,
    )
    return resp.json()


def slack_manifest(base: str) -> dict:
    """Manifest for api.slack.com -> 'Create New App -> From a manifest'.
    Event subscriptions point at the public endpoint; socket_mode_enabled lets
    the same app work from localhost with just an app-level token (xapp-)."""
    return {
        "display_information": {
            "name": "Varda",
            "description": "AML investigations — mention @Varda to investigate accounts and get reports.",
            "background_color": "#0f172a",
        },
        "features": {
            "app_home": {  # required for the message.im subscription to deliver DMs
                "home_tab_enabled": False,
                "messages_tab_enabled": True,
                "messages_tab_read_only_enabled": False,
            },
            "bot_user": {"display_name": "Varda", "always_online": True},
        },
        "oauth_config": {
            "redirect_urls": [slack_callback_url(base)],
            "scopes": {"bot": SLACK_BOT_SCOPES},
        },
        "settings": {
            "event_subscriptions": {
                "request_url": f"{base}/api/hooks/slack",
                "bot_events": ["app_mention", "message.im"],
            },
            "interactivity": {"is_enabled": False},
            "org_deploy_enabled": False,
            "socket_mode_enabled": True,
            "token_rotation_enabled": False,
        },
    }
