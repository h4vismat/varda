"""Operational app DB (data/varda_app.db): investigations, hypotheses,
investigation steps, reports, integration settings, and delivery log.

Kept separate from varda.db on purpose: `python -m app.ingest` rebuilds the
analytics DB from scratch, and operational state (investigations, integration
credentials) must survive that.
"""

import hashlib
import json
import secrets
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_DB_PATH = ROOT / "data" / "varda_app.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE TABLE IF NOT EXISTS investigations (
    investigation_id TEXT PRIMARY KEY,
    title            TEXT NOT NULL,
    subject          TEXT,
    status           TEXT NOT NULL DEFAULT 'queued'
                     CHECK (status IN ('queued', 'running', 'completed', 'failed')),
    trigger_source   TEXT NOT NULL DEFAULT 'manual'
                     CHECK (trigger_source IN ('manual', 'slack', 'teams', 'api', 'simulated')),
    requester        TEXT,
    alert_id         TEXT,
    verdict          TEXT CHECK (verdict IN ('escalate', 'dismiss', 'inconclusive')),
    summary          TEXT,
    error            TEXT,
    created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE TABLE IF NOT EXISTS investigation_accounts (
    investigation_id TEXT NOT NULL REFERENCES investigations(investigation_id),
    account_id       TEXT NOT NULL,
    PRIMARY KEY (investigation_id, account_id)
);

CREATE TABLE IF NOT EXISTS hypotheses (
    hypothesis_id    TEXT PRIMARY KEY,
    investigation_id TEXT NOT NULL REFERENCES investigations(investigation_id),
    seq              INTEGER NOT NULL,
    statement        TEXT NOT NULL,
    status           TEXT NOT NULL DEFAULT 'proposed'
                     CHECK (status IN ('proposed', 'supported', 'refuted', 'inconclusive')),
    evidence         TEXT,
    created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX IF NOT EXISTS idx_hypotheses_inv ON hypotheses(investigation_id);

CREATE TABLE IF NOT EXISTS investigation_steps (
    step_id          TEXT PRIMARY KEY,
    investigation_id TEXT NOT NULL REFERENCES investigations(investigation_id),
    seq              INTEGER NOT NULL,
    kind             TEXT NOT NULL,
    name             TEXT,
    payload          TEXT,
    created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX IF NOT EXISTS idx_inv_steps_inv ON investigation_steps(investigation_id);

CREATE TABLE IF NOT EXISTS reports (
    report_id        TEXT PRIMARY KEY,
    investigation_id TEXT NOT NULL REFERENCES investigations(investigation_id),
    kind             TEXT NOT NULL DEFAULT 'summary' CHECK (kind IN ('summary', 'sar')),
    body_md          TEXT NOT NULL,
    created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX IF NOT EXISTS idx_reports_inv ON reports(investigation_id);

CREATE TABLE IF NOT EXISTS delivery_log (
    delivery_id      TEXT PRIMARY KEY,
    report_id        TEXT REFERENCES reports(report_id),
    investigation_id TEXT REFERENCES investigations(investigation_id),
    channel          TEXT NOT NULL CHECK (channel IN ('slack', 'teams', 'gmail', 'resend', 'simulated')),
    target           TEXT,
    status           TEXT NOT NULL CHECK (status IN ('sent', 'simulated', 'failed')),
    detail           TEXT,
    created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE TABLE IF NOT EXISTS schedules (
    schedule_id      TEXT PRIMARY KEY,
    subject          TEXT,
    source           TEXT NOT NULL DEFAULT 'simulated',
    account_ids      TEXT NOT NULL DEFAULT '[]',
    alert_id         TEXT,
    interval_seconds INTEGER NOT NULL,
    channel          TEXT NOT NULL DEFAULT 'simulated'
                     CHECK (channel IN ('slack', 'teams', 'gmail', 'resend', 'simulated')),
    target           TEXT,
    requester        TEXT,
    enabled          INTEGER NOT NULL DEFAULT 1,
    next_run_at      TEXT,
    last_run_at      TEXT,
    last_investigation_id TEXT,
    created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX IF NOT EXISTS idx_schedules_due ON schedules(enabled, next_run_at);

CREATE TABLE IF NOT EXISTS users (
    user_id       TEXT PRIMARY KEY,
    provider      TEXT NOT NULL,
    provider_sub  TEXT NOT NULL,
    email         TEXT,
    name          TEXT,
    avatar_url    TEXT,
    dataset       TEXT,
    onboarded     INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    last_login_at TEXT,
    UNIQUE (provider, provider_sub)
);

CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY,
    user_id    TEXT NOT NULL REFERENCES users(user_id),
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);

CREATE TABLE IF NOT EXISTS oauth_states (
    state      TEXT PRIMARY KEY,
    provider   TEXT NOT NULL,
    payload    TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE TABLE IF NOT EXISTS slack_installations (
    team_id           TEXT PRIMARY KEY,
    team_name         TEXT,
    bot_token         TEXT NOT NULL DEFAULT '',
    bot_user_id       TEXT,
    default_channel   TEXT,
    installer_user_id TEXT,
    created_at        TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at        TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
"""

# CREATE statements reissued when migrating CHECK constraints
_CHANNEL_TABLES = {
    "delivery_log": """CREATE TABLE delivery_log (
    delivery_id      TEXT PRIMARY KEY,
    report_id        TEXT REFERENCES reports(report_id),
    investigation_id TEXT REFERENCES investigations(investigation_id),
    channel          TEXT NOT NULL CHECK (channel IN ('slack', 'teams', 'gmail', 'resend', 'simulated')),
    target           TEXT,
    status           TEXT NOT NULL CHECK (status IN ('sent', 'simulated', 'failed')),
    detail           TEXT,
    created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
)""",
    "schedules": """CREATE TABLE schedules (
    schedule_id      TEXT PRIMARY KEY,
    subject          TEXT,
    source           TEXT NOT NULL DEFAULT 'simulated',
    account_ids      TEXT NOT NULL DEFAULT '[]',
    alert_id         TEXT,
    interval_seconds INTEGER NOT NULL,
    channel          TEXT NOT NULL DEFAULT 'simulated'
                     CHECK (channel IN ('slack', 'teams', 'gmail', 'resend', 'simulated')),
    target           TEXT,
    requester        TEXT,
    enabled          INTEGER NOT NULL DEFAULT 1,
    next_run_at      TEXT,
    last_run_at      TEXT,
    last_investigation_id TEXT,
    created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
)""",
}


def _migrate_channel_checks(conn: sqlite3.Connection) -> None:
    """Rebuild channel-CHECKed tables when they predate the 'resend' value.
    SQLite can't alter CHECK constraints — rename, recreate, copy, drop."""
    for name, create_sql in _CHANNEL_TABLES.items():
        row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (name,)
        ).fetchone()
        if row and "'resend'" not in row["sql"]:
            conn.execute(f"ALTER TABLE {name} RENAME TO {name}_old")
            conn.execute(create_sql)
            conn.execute(f"INSERT INTO {name} SELECT * FROM {name}_old")
            conn.execute(f"DROP TABLE {name}_old")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_schedules_due ON schedules(enabled, next_run_at)")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS datasets (
            name         TEXT PRIMARY KEY,
            path         TEXT NOT NULL,
            source       TEXT,
            n_parties    INTEGER NOT NULL DEFAULT 0,
            n_accounts   INTEGER NOT NULL DEFAULT 0,
            n_movements  INTEGER NOT NULL DEFAULT 0,
            n_alerts     INTEGER NOT NULL DEFAULT 0,
            active       INTEGER NOT NULL DEFAULT 0,
            created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%fZ', 'now'))
        )""")
    # gmail channel retired in favour of resend — migrate stored references
    conn.execute("UPDATE schedules SET channel='resend' WHERE channel='gmail'")
    conn.execute("UPDATE delivery_log SET channel='resend' WHERE channel='gmail'")
    conn.commit()


def connect_app(db_path: Path = APP_DB_PATH) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _add_columns(conn: sqlite3.Connection, table: str, columns: dict[str, str]) -> None:
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    if not exists:
        return  # created later (e.g. datasets in _migrate_channel_checks)
    existing = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
    for name, decl in columns.items():
        if name not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")


def ensure_app_db(db_path: Path = APP_DB_PATH) -> sqlite3.Connection:
    conn = connect_app(db_path)
    conn.executescript(SCHEMA)
    _migrate_channel_checks(conn)  # creates tables not in SCHEMA (e.g. datasets)
    _add_columns(conn, "investigations", {
        "schedule_id": "TEXT",
        "user_id": "TEXT",
        "dataset": "TEXT",
    })
    _add_columns(conn, "datasets", {"user_id": "TEXT"})
    _add_columns(conn, "schedules", {"user_id": "TEXT", "dataset": "TEXT"})
    _add_columns(conn, "oauth_states", {"payload": "TEXT"})
    _migrate_slack_install(conn)
    return conn


def _migrate_slack_install(conn: sqlite3.Connection) -> None:
    """Installs done before slack_installations existed live in settings —
    copy them into the table once so events route per workspace."""
    team_id = get_setting(conn, "slack_team_id")
    token = get_setting(conn, "slack_bot_token")
    if not (team_id and token):
        return
    exists = conn.execute(
        "SELECT 1 FROM slack_installations WHERE team_id = ?", (team_id,)
    ).fetchone()
    if exists:
        return
    conn.execute(
        "INSERT INTO slack_installations "
        "(team_id, team_name, bot_token, default_channel) VALUES (?, ?, ?, ?)",
        (team_id, get_setting(conn, "slack_team_name") or None, token,
         get_setting(conn, "slack_channel") or None),
    )
    conn.commit()


def dicts(cursor: sqlite3.Cursor) -> list[dict]:
    return [dict(r) for r in cursor.fetchall()]


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


# --- settings ---

def get_setting(conn: sqlite3.Connection, key: str, default: str = "") -> str:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO settings (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
        "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')",
        (key, value),
    )


def all_settings(conn: sqlite3.Connection) -> dict[str, str]:
    return {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM settings")}


# --- investigations ---

def create_investigation(
    conn: sqlite3.Connection,
    title: str,
    subject: str | None = None,
    trigger_source: str = "manual",
    requester: dict | None = None,
    alert_id: str | None = None,
    account_ids: list[str] | None = None,
    schedule_id: str | None = None,
    user_id: str | None = None,
    dataset: str | None = None,
) -> str:
    inv_id = new_id("inv")
    conn.execute(
        "INSERT INTO investigations (investigation_id, title, subject, trigger_source, requester, alert_id, schedule_id, user_id, dataset) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (inv_id, title, subject, trigger_source,
         json.dumps(requester) if requester else None, alert_id, schedule_id,
         user_id, dataset),
    )
    for acct in account_ids or []:
        conn.execute(
            "INSERT OR IGNORE INTO investigation_accounts (investigation_id, account_id) VALUES (?, ?)",
            (inv_id, acct),
        )
    return inv_id


def update_investigation(conn: sqlite3.Connection, inv_id: str, **fields) -> None:
    allowed = {"title", "status", "verdict", "summary", "error"}
    sets, params = [], []
    for k, v in fields.items():
        if k in allowed:
            sets.append(f"{k} = ?")
            params.append(v)
    if not sets:
        return
    sets.append("updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')")
    conn.execute(
        f"UPDATE investigations SET {', '.join(sets)} WHERE investigation_id = ?",
        (*params, inv_id),
    )


def get_investigation(conn: sqlite3.Connection, inv_id: str) -> dict | None:
    row = conn.execute(
        "SELECT * FROM investigations WHERE investigation_id = ?", (inv_id,)
    ).fetchone()
    if row is None:
        return None
    inv = dict(row)
    if inv.get("requester"):
        try:
            inv["requester"] = json.loads(inv["requester"])
        except json.JSONDecodeError:
            pass
    return inv


def list_investigations(
    conn: sqlite3.Connection,
    status: str | None = None,
    user_id: str | None = None,
) -> list[dict]:
    sql = "SELECT * FROM investigations WHERE 1=1"
    params: list = []
    if status:
        sql += " AND status = ?"
        params.append(status)
    if user_id:
        # shared rows (user_id NULL — e.g. Slack-triggered work) are visible
        # to everyone, same rule as _owns / list_datasets
        sql += " AND (user_id = ? OR user_id IS NULL)"
        params.append(user_id)
    sql += " ORDER BY created_at DESC"
    invs = dicts(conn.execute(sql, params))
    for inv in invs:
        inv["accounts"] = [
            r["account_id"]
            for r in conn.execute(
                "SELECT account_id FROM investigation_accounts WHERE investigation_id = ?",
                (inv["investigation_id"],),
            )
        ]
    return invs


def investigation_accounts(conn: sqlite3.Connection, inv_id: str) -> list[str]:
    return [
        r["account_id"]
        for r in conn.execute(
            "SELECT account_id FROM investigation_accounts WHERE investigation_id = ?",
            (inv_id,),
        )
    ]


def add_investigation_accounts(conn: sqlite3.Connection, inv_id: str, account_ids: list[str]) -> None:
    for acct in account_ids:
        conn.execute(
            "INSERT OR IGNORE INTO investigation_accounts (investigation_id, account_id) VALUES (?, ?)",
            (inv_id, acct),
        )


# --- hypotheses ---

def add_hypothesis(conn: sqlite3.Connection, inv_id: str, statement: str) -> str:
    hyp_id = new_id("hyp")
    (seq,) = conn.execute(
        "SELECT COALESCE(MAX(seq), 0) + 1 FROM hypotheses WHERE investigation_id = ?",
        (inv_id,),
    ).fetchone()
    conn.execute(
        "INSERT INTO hypotheses (hypothesis_id, investigation_id, seq, statement) VALUES (?, ?, ?, ?)",
        (hyp_id, inv_id, seq, statement),
    )
    return hyp_id


def update_hypothesis(
    conn: sqlite3.Connection, hypothesis_id: str, status: str, evidence: str | None = None
) -> bool:
    cur = conn.execute(
        "UPDATE hypotheses SET status = ?, evidence = ?, "
        "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE hypothesis_id = ?",
        (status, evidence, hypothesis_id),
    )
    return cur.rowcount > 0


def list_hypotheses(conn: sqlite3.Connection, inv_id: str) -> list[dict]:
    return dicts(conn.execute(
        "SELECT * FROM hypotheses WHERE investigation_id = ? ORDER BY seq", (inv_id,)
    ))


# --- steps ---

def add_step(
    conn: sqlite3.Connection,
    inv_id: str,
    kind: str,
    name: str | None = None,
    payload: dict | str | None = None,
) -> int:
    (seq,) = conn.execute(
        "SELECT COALESCE(MAX(seq), 0) + 1 FROM investigation_steps WHERE investigation_id = ?",
        (inv_id,),
    ).fetchone()
    conn.execute(
        "INSERT INTO investigation_steps (step_id, investigation_id, seq, kind, name, payload) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (new_id("st"), inv_id, seq, kind, name,
         payload if isinstance(payload, str) else json.dumps(payload, default=str)),
    )
    return seq


def list_steps(conn: sqlite3.Connection, inv_id: str) -> list[dict]:
    return dicts(conn.execute(
        "SELECT * FROM investigation_steps WHERE investigation_id = ? ORDER BY seq",
        (inv_id,),
    ))


# --- reports ---

def add_report(
    conn: sqlite3.Connection, inv_id: str, body_md: str, kind: str = "summary"
) -> str:
    report_id = new_id("rep")
    conn.execute(
        "INSERT INTO reports (report_id, investigation_id, kind, body_md) VALUES (?, ?, ?, ?)",
        (report_id, inv_id, kind, body_md),
    )
    return report_id


def get_report(conn: sqlite3.Connection, report_id: str) -> dict | None:
    row = conn.execute("SELECT * FROM reports WHERE report_id = ?", (report_id,)).fetchone()
    return dict(row) if row else None


def list_reports(conn: sqlite3.Connection, inv_id: str) -> list[dict]:
    return dicts(conn.execute(
        "SELECT * FROM reports WHERE investigation_id = ? ORDER BY created_at", (inv_id,)
    ))


# --- delivery log ---

def log_delivery(
    conn: sqlite3.Connection,
    channel: str,
    target: str | None,
    status: str,
    detail: str | None = None,
    report_id: str | None = None,
    investigation_id: str | None = None,
) -> str:
    delivery_id = new_id("del")
    conn.execute(
        "INSERT INTO delivery_log "
        "(delivery_id, report_id, investigation_id, channel, target, status, detail) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (delivery_id, report_id, investigation_id, channel, target, status, detail),
    )
    return delivery_id


def list_deliveries(
    conn: sqlite3.Connection,
    inv_id: str | None = None,
    report_id: str | None = None,
    limit: int = 50,
) -> list[dict]:
    sql = "SELECT * FROM delivery_log WHERE 1=1"
    params: list = []
    if inv_id:
        sql += " AND investigation_id = ?"
        params.append(inv_id)
    if report_id:
        sql += " AND report_id = ?"
        params.append(report_id)
    sql += " ORDER BY created_at DESC LIMIT ?"
    params.append(limit)
    return dicts(conn.execute(sql, params))


# --- schedules (recurring investigations) ---

def _sched_row(row: sqlite3.Row) -> dict:
    sched = dict(row)
    for key in ("account_ids", "requester"):
        try:
            sched[key] = json.loads(sched[key]) if sched.get(key) else (
                [] if key == "account_ids" else None)
        except json.JSONDecodeError:
            sched[key] = [] if key == "account_ids" else None
    sched["enabled"] = bool(sched["enabled"])
    return sched


def create_schedule(
    conn: sqlite3.Connection,
    subject: str | None,
    source: str,
    interval_seconds: int,
    channel: str,
    account_ids: list[str] | None = None,
    alert_id: str | None = None,
    target: str | None = None,
    requester: dict | None = None,
    next_run_at: str | None = None,
    user_id: str | None = None,
    dataset: str | None = None,
) -> str:
    sched_id = new_id("sch")
    conn.execute(
        "INSERT INTO schedules (schedule_id, subject, source, account_ids, alert_id, "
        "interval_seconds, channel, target, requester, next_run_at, user_id, dataset) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (sched_id, subject, source, json.dumps(account_ids or []), alert_id,
         int(interval_seconds), channel, target,
         json.dumps(requester) if requester else None, next_run_at,
         user_id, dataset),
    )
    return sched_id


def get_schedule(conn: sqlite3.Connection, sched_id: str) -> dict | None:
    row = conn.execute(
        "SELECT * FROM schedules WHERE schedule_id = ?", (sched_id,)
    ).fetchone()
    return _sched_row(row) if row else None


def list_schedules(conn: sqlite3.Connection, user_id: str | None = None) -> list[dict]:
    sql = "SELECT * FROM schedules"
    params: list = []
    if user_id:
        sql += " WHERE (user_id = ? OR user_id IS NULL)"
        params.append(user_id)
    sql += " ORDER BY enabled DESC, created_at DESC"
    return [_sched_row(r) for r in conn.execute(sql, params)]


def due_schedules(conn: sqlite3.Connection) -> list[dict]:
    return [_sched_row(r) for r in conn.execute(
        "SELECT * FROM schedules WHERE enabled = 1 AND next_run_at IS NOT NULL "
        "AND next_run_at <= strftime('%Y-%m-%dT%H:%M:%fZ', 'now') "
        "ORDER BY next_run_at"
    )]


def update_schedule(conn: sqlite3.Connection, sched_id: str, **fields) -> None:
    allowed = {"enabled", "next_run_at", "last_run_at", "last_investigation_id"}
    sets, params = [], []
    for k, v in fields.items():
        if k in allowed:
            sets.append(f"{k} = ?")
            params.append(int(v) if k == "enabled" else v)
    if sets:
        conn.execute(
            f"UPDATE schedules SET {', '.join(sets)} WHERE schedule_id = ?",
            (*params, sched_id),
        )


# --- users / sessions / oauth states (sign-in with Google/GitHub) ---

SESSION_TTL_DAYS = 30
OAUTH_STATE_TTL_MINUTES = 10


def _utc_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def upsert_user(
    conn: sqlite3.Connection,
    provider: str,
    provider_sub: str,
    email: str | None,
    name: str | None,
    avatar_url: str | None,
) -> str:
    """Find-or-create the user for an OAuth identity; refreshes profile fields
    and last_login_at. Returns user_id."""
    row = conn.execute(
        "SELECT user_id FROM users WHERE provider = ? AND provider_sub = ?",
        (provider, provider_sub),
    ).fetchone()
    now = _utc_iso(datetime.now(timezone.utc))
    if row:
        user_id = row["user_id"]
        conn.execute(
            "UPDATE users SET email = ?, name = ?, avatar_url = ?, last_login_at = ? "
            "WHERE user_id = ?",
            (email, name, avatar_url, now, user_id),
        )
        return user_id
    user_id = new_id("usr")
    conn.execute(
        "INSERT INTO users (user_id, provider, provider_sub, email, name, avatar_url, last_login_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (user_id, provider, provider_sub, email, name, avatar_url, now),
    )
    return user_id


def get_user(conn: sqlite3.Connection, user_id: str) -> dict | None:
    row = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
    if not row:
        return None
    user = dict(row)
    user["onboarded"] = bool(user["onboarded"])
    return user


def update_user(conn: sqlite3.Connection, user_id: str, **fields) -> None:
    allowed = {"email", "name", "avatar_url", "dataset", "onboarded", "last_login_at"}
    sets, params = [], []
    for k, v in fields.items():
        if k in allowed:
            sets.append(f"{k} = ?")
            params.append(int(v) if k == "onboarded" else v)
    if sets:
        conn.execute(
            f"UPDATE users SET {', '.join(sets)} WHERE user_id = ?",
            (*params, user_id),
        )


def create_session(conn: sqlite3.Connection, user_id: str) -> str:
    """Returns the raw cookie token; only its hash is stored."""
    token = secrets.token_urlsafe(32)
    expires = _utc_iso(datetime.now(timezone.utc) + timedelta(days=SESSION_TTL_DAYS))
    conn.execute(
        "INSERT INTO sessions (session_id, user_id, expires_at) VALUES (?, ?, ?)",
        (hashlib.sha256(token.encode()).hexdigest(), user_id, expires),
    )
    return token


def get_session_user(conn: sqlite3.Connection, token: str | None) -> dict | None:
    """Cookie token -> user dict, or None (invalid/expired session)."""
    if not token:
        return None
    sid = hashlib.sha256(token.encode()).hexdigest()
    row = conn.execute(
        "SELECT s.session_id, u.* FROM sessions s JOIN users u ON u.user_id = s.user_id "
        "WHERE s.session_id = ? AND s.expires_at > strftime('%Y-%m-%dT%H:%M:%fZ', 'now')",
        (sid,),
    ).fetchone()
    if not row:
        return None
    user = dict(row)
    user.pop("session_id", None)
    user["onboarded"] = bool(user["onboarded"])
    return user


def delete_session(conn: sqlite3.Connection, token: str | None) -> None:
    if token:
        conn.execute(
            "DELETE FROM sessions WHERE session_id = ?",
            (hashlib.sha256(token.encode()).hexdigest(),),
        )


def delete_user(conn: sqlite3.Connection, user_id: str) -> list[str]:
    """Delete a user and everything they own: sessions, schedules, imported
    datasets (registry rows), investigations with their hypotheses, steps,
    reports and deliveries, then the user row. Returns the db paths of the
    removed datasets so the caller can delete the files after commit."""
    inv_ids = [
        r["investigation_id"]
        for r in conn.execute(
            "SELECT investigation_id FROM investigations WHERE user_id = ?",
            (user_id,),
        )
    ]
    if inv_ids:
        marks = ",".join("?" for _ in inv_ids)
        rep_ids = [
            r["report_id"]
            for r in conn.execute(
                f"SELECT report_id FROM reports WHERE investigation_id IN ({marks})",
                inv_ids,
            )
        ]
        if rep_ids:
            conn.execute(
                f"DELETE FROM delivery_log WHERE report_id IN "
                f"({','.join('?' for _ in rep_ids)})",
                rep_ids,
            )
        conn.execute(
            f"DELETE FROM delivery_log WHERE investigation_id IN ({marks})", inv_ids)
        conn.execute(f"DELETE FROM reports WHERE investigation_id IN ({marks})", inv_ids)
        conn.execute(
            f"DELETE FROM investigation_steps WHERE investigation_id IN ({marks})",
            inv_ids,
        )
        conn.execute(
            f"DELETE FROM hypotheses WHERE investigation_id IN ({marks})", inv_ids)
        conn.execute(
            f"DELETE FROM investigation_accounts WHERE investigation_id IN ({marks})",
            inv_ids,
        )
        conn.execute("DELETE FROM investigations WHERE user_id = ?", (user_id,))
    conn.execute("DELETE FROM schedules WHERE user_id = ?", (user_id,))
    dataset_paths = [
        r["path"]
        for r in conn.execute(
            "SELECT path FROM datasets WHERE user_id = ?", (user_id,))
    ]
    conn.execute("DELETE FROM datasets WHERE user_id = ?", (user_id,))
    conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
    conn.execute(
        "UPDATE slack_installations SET installer_user_id = NULL "
        "WHERE installer_user_id = ?",
        (user_id,),
    )
    conn.execute("DELETE FROM users WHERE user_id = ?", (user_id,))
    return dataset_paths


def create_oauth_state(
    conn: sqlite3.Connection, provider: str,
    state: str | None = None, payload: dict | None = None,
) -> str:
    """Insert a CSRF state; `payload` rides along and comes back on pop
    (Slack uses it for the post-install redirect + installer identity)."""
    conn.execute("DELETE FROM oauth_states WHERE created_at < "
                 "strftime('%Y-%m-%dT%H:%M:%fZ', 'now', '-1 day')")
    state = state or secrets.token_urlsafe(24)
    conn.execute(
        "INSERT INTO oauth_states (state, provider, payload) VALUES (?, ?, ?)",
        (state, provider, json.dumps(payload) if payload else None))
    return state


def pop_oauth_state(conn: sqlite3.Connection, provider: str, state: str) -> dict | None:
    """Consume a CSRF state: {payload} when it exists, matches the provider
    and is fresh (< TTL), else None. Deletes it either way so it can't be
    replayed."""
    row = conn.execute(
        "SELECT payload FROM oauth_states WHERE state = ? AND provider = ? AND "
        "created_at > strftime('%Y-%m-%dT%H:%M:%fZ', 'now', ?)",
        (state, provider, f"-{OAUTH_STATE_TTL_MINUTES} minutes"),
    ).fetchone()
    conn.execute("DELETE FROM oauth_states WHERE state = ?", (state,))
    if row is None:
        return None
    try:
        return {"payload": json.loads(row["payload"]) if row["payload"] else None}
    except json.JSONDecodeError:
        return {"payload": None}


# --- slack installations (one row per workspace that ran "Add to Slack") ---

def upsert_slack_installation(
    conn: sqlite3.Connection,
    team_id: str,
    team_name: str | None = None,
    bot_token: str = "",
    bot_user_id: str | None = None,
    default_channel: str | None = None,
    installer_user_id: str | None = None,
) -> None:
    conn.execute(
        "INSERT INTO slack_installations "
        "(team_id, team_name, bot_token, bot_user_id, default_channel, installer_user_id) "
        "VALUES (?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(team_id) DO UPDATE SET "
        "team_name = excluded.team_name, "
        "bot_token = CASE WHEN excluded.bot_token != '' THEN excluded.bot_token "
        "                 ELSE slack_installations.bot_token END, "
        "bot_user_id = COALESCE(excluded.bot_user_id, slack_installations.bot_user_id), "
        "default_channel = COALESCE(excluded.default_channel, slack_installations.default_channel), "
        "installer_user_id = COALESCE(excluded.installer_user_id, slack_installations.installer_user_id), "
        "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')",
        (team_id, team_name, bot_token, bot_user_id, default_channel, installer_user_id),
    )


def get_slack_installation(conn: sqlite3.Connection, team_id: str) -> dict | None:
    row = conn.execute(
        "SELECT * FROM slack_installations WHERE team_id = ?", (team_id,)
    ).fetchone()
    return dict(row) if row else None


def list_slack_installations(conn: sqlite3.Connection) -> list[dict]:
    return dicts(conn.execute(
        "SELECT * FROM slack_installations ORDER BY updated_at DESC"
    ))


def delete_slack_installation(conn: sqlite3.Connection, team_id: str) -> bool:
    cur = conn.execute(
        "DELETE FROM slack_installations WHERE team_id = ?", (team_id,))
    return cur.rowcount > 0
