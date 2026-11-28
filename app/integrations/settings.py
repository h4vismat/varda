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
    "slack_client_id": False,      # app-level, for the "Add to Slack" OAuth flow
    "slack_client_secret": True,   # app-level, exchanges the OAuth code
    "slack_team_id": False,        # set by the OAuth callback
    "slack_team_name": False,      # set by the OAuth callback
    "slack_oauth_state": True,     # transient CSRF nonce for the OAuth flow
    "slack_oauth_next": True,      # transient SPA path to land on after install
    # resend (email API)
    "resend_api_key": True,        # re_…
    "resend_from": False,          # default "Varda <investigacoes@varda.vilverin.com>"
    "resend_to": False,            # default recipient for reports
    # sign-in (Google/GitHub OAuth) — configuring one provider enables auth
    "google_client_id": False,     # console.cloud.google.com OAuth client
    "google_client_secret": True,
    "github_client_id": False,     # github.com/settings/developers OAuth app
    "github_client_secret": True,
    "auth_required": False,        # '1' -> require sign-in even without providers
    "dev_login": False,            # '1' -> "continue without sign-in" button
    # behaviour
    "auto_deliver": False,         # '1' -> auto-send report to requester channel
    # deployment
    "base_url": False,             # public API base, e.g. https://varda-aml.fly.dev
}

SECRET_KEYS = {k for k, secret in SETTING_KEYS.items() if secret}
ALL_KEYS = list(SETTING_KEYS)

# App-level Slack credentials belong to the operator, not the end user —
# they come from env (.env / fly secrets), are never writable via the API,
# and env values overwrite the settings row on every boot.
ENV_ONLY_KEYS = {
    "slack_client_id", "slack_client_secret",
    "slack_app_token", "slack_signing_secret",
}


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
            "env": key in ENV_ONLY_KEYS,
        }
    return out


try:
    from app import appdb
except ImportError:  # running with app/ itself on sys.path (uvicorn api:app)
    import appdb


def apply_updates(conn, updates: dict[str, str]) -> list[str]:
    """Persist keys present in `updates`; unknown and env-managed keys are
    ignored. Returns the list of keys actually written."""
    written = []
    for key, value in updates.items():
        if key not in SETTING_KEYS or key in ENV_ONLY_KEYS:
            continue
        appdb.set_setting(conn, key, str(value).strip())
        written.append(key)
    return written


# env var -> setting key: seeds credentials from .env / fly secrets on startup
ENV_KEYS = {
    "RESEND_API_KEY": "resend_api_key",
    "RESEND_FROM": "resend_from",
    "RESEND_TO": "resend_to",
    "SLACK_CLIENT_ID": "slack_client_id",
    "SLACK_CLIENT_SECRET": "slack_client_secret",
    "SLACK_APP_TOKEN": "slack_app_token",
    "SLACK_SIGNING_SECRET": "slack_signing_secret",
    "SLACK_BOT_TOKEN": "slack_bot_token",
    "BASE_URL": "base_url",
    "GOOGLE_CLIENT_ID": "google_client_id",
    "GOOGLE_CLIENT_SECRET": "google_client_secret",
    "GITHUB_CLIENT_ID": "github_client_id",
    "GITHUB_CLIENT_SECRET": "github_client_secret",
    "AUTH_REQUIRED": "auth_required",
    "DEV_LOGIN": "dev_login",
}


def bootstrap_env(conn) -> list[str]:
    """Write env-provided values into settings. App-level keys in
    ENV_ONLY_KEYS are env-authoritative — overwritten on every boot.
    Other keys seed empty slots only (the UI value wins once set)."""
    import os

    seeded = []
    for env_key, key in ENV_KEYS.items():
        value = os.environ.get(env_key, "").strip()
        if not value:
            continue
        if key in ENV_ONLY_KEYS or not appdb.get_setting(conn, key):
            appdb.set_setting(conn, key, value)
            seeded.append(key)
    if seeded:
        conn.commit()
    return seeded
