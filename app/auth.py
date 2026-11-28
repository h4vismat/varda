"""Sign-in with Google / GitHub — OAuth2 authorization-code flows that land
a `varda_session` cookie, plus the session helpers the API uses on every
request.

Provider credentials come from the settings table (seeded from env — see
integrations/settings.ENV_KEYS): google_client_id/secret, github_client_id/
secret. Auth is on when at least one provider is configured or the
`auth_required` setting is '1'; with no providers the app stays open
(single-user local mode, as before).

DEV_LOGIN=1 (or any request from localhost) also offers a "continue without
sign-in" button that creates a session for a local dev user — handy for
testing the onboarding without real OAuth apps.
"""
from __future__ import annotations

import urllib.parse

import requests

try:
    from app import appdb
    from app.integrations import oauth as slack_oauth
    from app.integrations import settings as integ
except ImportError:  # running with app/ itself on sys.path (uvicorn api:app)
    import appdb
    from integrations import oauth as slack_oauth
    from integrations import settings as integ

COOKIE_NAME = "varda_session"

PROVIDERS = {
    "google": {
        "label": "Google",
        "client_id": "google_client_id",
        "client_secret": "google_client_secret",
        "authorize": "https://accounts.google.com/o/oauth2/v2/auth",
        "scope": "openid email profile",
    },
    "github": {
        "label": "GitHub",
        "client_id": "github_client_id",
        "client_secret": "github_client_secret",
        "authorize": "https://github.com/login/oauth/authorize",
        "scope": "read:user user:email",
    },
}

_GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
_GOOGLE_USERINFO = "https://openidconnect.googleapis.com/v1/userinfo"
_GITHUB_TOKEN = "https://github.com/login/oauth/access_token"
_GITHUB_USER = "https://api.github.com/user"
_GITHUB_EMAILS = "https://api.github.com/user/emails"


def configured_providers(settings: dict[str, str]) -> list[dict]:
    """[{id, label}] for providers with client_id+secret configured."""
    return [
        {"id": pid, "label": p["label"]}
        for pid, p in PROVIDERS.items()
        if settings.get(p["client_id"]) and settings.get(p["client_secret"])
    ]


def auth_enabled(settings: dict[str, str]) -> bool:
    """Auth gates the app when a provider is configured or it's forced on."""
    return bool(configured_providers(settings)) or integ.enabled(settings, "auth_required")


def dev_login_enabled(settings: dict[str, str], base: str) -> bool:
    """The "continue without sign-in" bypass — '1' forces it on, '0' forces
    it off, unset defaults to on for localhost (a real OAuth round-trip is
    usually overkill in dev)."""
    if settings.get("dev_login"):
        return integ.enabled(settings, "dev_login")
    host = urllib.parse.urlparse(base).hostname or ""
    return host in ("localhost", "127.0.0.1")


def callback_url(base: str, provider: str) -> str:
    return f"{base}/api/auth/{provider}/callback"


def authorize_url(provider: str, client_id: str, base: str, state: str) -> str:
    p = PROVIDERS[provider]
    params = {
        "client_id": client_id,
        "redirect_uri": callback_url(base, provider),
        "response_type": "code",
        "scope": p["scope"],
        "state": state,
    }
    return f"{p['authorize']}?{urllib.parse.urlencode(params)}"


def _exchange_google(settings: dict[str, str], code: str, base: str) -> dict:
    data = requests.post(
        _GOOGLE_TOKEN,
        data={
            "client_id": settings.get("google_client_id", ""),
            "client_secret": settings.get("google_client_secret", ""),
            "code": code,
            "grant_type": "authorization_code",
            "redirect_uri": callback_url(base, "google"),
        },
        timeout=15,
    ).json()
    token = data.get("access_token")
    if not token:
        raise ValueError(data.get("error_description") or data.get("error") or "token exchange failed")
    info = requests.get(
        _GOOGLE_USERINFO, headers={"Authorization": f"Bearer {token}"}, timeout=15
    ).json()
    if not info.get("sub"):
        raise ValueError("google userinfo returned no sub")
    return {
        "sub": str(info["sub"]),
        "email": info.get("email"),
        "name": info.get("name") or info.get("email"),
        "avatar_url": info.get("picture"),
    }


def _exchange_github(settings: dict[str, str], code: str, base: str) -> dict:
    data = requests.post(
        _GITHUB_TOKEN,
        data={
            "client_id": settings.get("github_client_id", ""),
            "client_secret": settings.get("github_client_secret", ""),
            "code": code,
            "redirect_uri": callback_url(base, "github"),
        },
        headers={"Accept": "application/json"},
        timeout=15,
    ).json()
    token = data.get("access_token")
    if not token:
        raise ValueError(data.get("error_description") or data.get("error") or "token exchange failed")
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    info = requests.get(_GITHUB_USER, headers=headers, timeout=15).json()
    if not info.get("id"):
        raise ValueError("github user lookup failed")
    email = info.get("email")
    if not email:  # private e-mail: fetch the primary verified address
        try:
            emails = requests.get(_GITHUB_EMAILS, headers=headers, timeout=15).json()
            primary = next((e for e in emails if e.get("primary")), None) or \
                next((e for e in emails if e.get("verified")), None)
            email = (primary or {}).get("email")
        except Exception:
            email = None
    return {
        "sub": str(info["id"]),
        "email": email,
        "name": info.get("name") or info.get("login"),
        "avatar_url": info.get("avatar_url"),
    }


def exchange_code(provider: str, settings: dict[str, str], code: str, base: str) -> dict:
    """code -> normalized profile {sub, email, name, avatar_url}."""
    if provider == "google":
        return _exchange_google(settings, code, base)
    if provider == "github":
        return _exchange_github(settings, code, base)
    raise ValueError(f"unknown provider {provider!r}")


def resolve_base_url(request, settings: dict[str, str]) -> str:
    return slack_oauth.resolve_base_url(request, settings)


def session_token(request) -> str | None:
    return request.cookies.get(COOKIE_NAME)


def set_session_cookie(response, token: str, base: str) -> None:
    response.set_cookie(
        COOKIE_NAME, token,
        max_age=appdb.SESSION_TTL_DAYS * 86400,
        httponly=True, samesite="lax",
        secure=base.startswith("https://"), path="/",
    )


def clear_session_cookie(response) -> None:
    response.delete_cookie(COOKIE_NAME, path="/")


def current_user(request) -> dict | None:
    """FastAPI dependency helper: cookie -> session -> user dict (or None)."""
    conn = appdb.ensure_app_db()
    try:
        return appdb.get_session_user(conn, session_token(request))
    finally:
        conn.close()
