"""Integration settings stored in the app DB and edited from the Settings screen.

Secrets (tokens, passwords, webhook URLs, signing secrets) are never returned
raw to the API — only a masked preview plus a `set` flag. Non-secret keys
(channel names, toggles, e-mail addresses) round-trip normally.
"""

# key -> secret?
SETTING_KEYS: dict[str, bool] = {
    # slack
    "slack_enabled": False,
    "slack_bot_token": True,       # xoxb-… (post messages, read mentions)
    "slack_app_token": True,       # xapp-… (socket mode)
    "slack_signing_secret": True,  # HTTP events endpoint verification
    "slack_channel": False,        # default channel for reports, e.g. #aml
    # teams
    "teams_enabled": False,
    "teams_incoming_webhook": True,  # channel webhook URL used to post reports
    "teams_outgoing_secret": True,   # HMAC shared secret for outgoing webhooks
    # gmail
    "gmail_enabled": False,
    "gmail_user": False,
    "gmail_app_password": True,
    "gmail_from": False,           # defaults to gmail_user
    "gmail_to": False,             # default recipient for reports
    # resend (email API — alternative to gmail smtp)
    "resend_api_key": True,        # re_…
    "resend_from": False,          # e.g. "Varda <onboarding@resend.dev>"
    "resend_to": False,            # default recipient for reports
    # behaviour
    "auto_deliver": False,         # '1' -> auto-send report to requester channel
}

SECRET_KEYS = {k for k, secret in SETTING_KEYS.items() if secret}
ALL_KEYS = list(SETTING_KEYS)


def mask(value: str) -> str:
    if not value:
        return ""
    tail = value[-4:] if len(value) > 4 else value
    return f"••••{tail}"


def enabled(settings: dict[str, str], key: str) -> bool:
    return settings.get(key, "") in ("1", "true", "yes")


def public_view(settings: dict[str, str]) -> dict[str, dict]:
    """API-facing view: secret values masked, with a `set` flag."""
    out = {}
    for key in ALL_KEYS:
        val = settings.get(key, "")
        out[key] = {
            "set": bool(val),
            "secret": key in SECRET_KEYS,
            "value": mask(val) if key in SECRET_KEYS else val,
        }
    return out


try:
    from app import appdb
except ImportError:  # running with app/ itself on sys.path (uvicorn api:app)
    import appdb


def apply_updates(conn, updates: dict[str, str]) -> list[str]:
    """Persist keys present in `updates`; unknown keys are ignored.
    Returns the list of keys actually written."""
    written = []
    for key, value in updates.items():
        if key not in SETTING_KEYS:
            continue
        appdb.set_setting(conn, key, str(value).strip())
        written.append(key)
    return written
