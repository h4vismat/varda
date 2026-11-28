"""Operational app DB (data/varda_app.db): investigations, hypotheses,
investigation steps, reports, integration settings, and delivery log.

Kept separate from varda.db on purpose: `python -m app.ingest` rebuilds the
analytics DB from scratch, and operational state (investigations, integration
credentials) must survive that.
"""

import json
import sqlite3
import uuid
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
    channel          TEXT NOT NULL CHECK (channel IN ('slack', 'teams', 'gmail', 'simulated')),
    target           TEXT,
    status           TEXT NOT NULL CHECK (status IN ('sent', 'simulated', 'failed')),
    detail           TEXT,
    created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
"""


def connect_app(db_path: Path = APP_DB_PATH) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def ensure_app_db(db_path: Path = APP_DB_PATH) -> sqlite3.Connection:
    conn = connect_app(db_path)
    conn.executescript(SCHEMA)
    return conn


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
) -> str:
    inv_id = new_id("inv")
    conn.execute(
        "INSERT INTO investigations (investigation_id, title, subject, trigger_source, requester, alert_id) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (inv_id, title, subject, trigger_source,
         json.dumps(requester) if requester else None, alert_id),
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


def list_investigations(conn: sqlite3.Connection, status: str | None = None) -> list[dict]:
    sql = "SELECT * FROM investigations"
    params: list = []
    if status:
        sql += " WHERE status = ?"
        params.append(status)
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
