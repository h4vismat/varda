"""Shared SQLite helpers used by detectors, UI pages, and LLM tools."""

import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "varda.db"


def connect(db_path: Path = DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def dicts(cursor: sqlite3.Cursor) -> list[dict]:
    return [dict(r) for r in cursor.fetchall()]


# --- alerts (written by detect.py, read by UI + LLM tools) ---

def insert_alert(
    conn: sqlite3.Connection,
    alert_id: str,
    pattern: str,
    severity: str,
    primary_account_id: str | None,
    window_start: str | None,
    window_end: str | None,
    score: float,
    summary: str,
    movement_ids: list[str],
) -> None:
    conn.execute(
        """INSERT INTO alerts
           (alert_id, pattern, severity, primary_account_id,
            window_start, window_end, score, summary)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (alert_id, pattern, severity, primary_account_id,
         window_start, window_end, score, summary),
    )
    conn.executemany(
        "INSERT INTO alert_movements (alert_id, movement_id) VALUES (?, ?)",
        [(alert_id, m) for m in movement_ids],
    )


def get_alert(conn: sqlite3.Connection, alert_id: str) -> dict | None:
    row = conn.execute("SELECT * FROM alerts WHERE alert_id = ?", (alert_id,)).fetchone()
    if row is None:
        return None
    alert = dict(row)
    alert["movements"] = dicts(conn.execute(
        "SELECT m.* FROM alert_movements am "
        "JOIN movements m ON m.movement_id = am.movement_id "
        "WHERE am.alert_id = ? ORDER BY m.settled_at",
        (alert_id,),
    ))
    return alert


def list_alerts(
    conn: sqlite3.Connection,
    pattern: str | None = None,
    severity: str | None = None,
) -> list[dict]:
    sql = "SELECT * FROM alerts WHERE 1=1"
    params: list = []
    if pattern:
        sql += " AND pattern = ?"
        params.append(pattern)
    if severity:
        sql += " AND severity = ?"
        params.append(severity)
    sql += " ORDER BY score DESC"
    return dicts(conn.execute(sql, params))


# --- investigation queries (LLM tools + case detail page) ---

def account_summary(conn: sqlite3.Connection, account_id: str) -> dict | None:
    acct = conn.execute(
        """SELECT a.*, p.tax_number_type, p.tax_number
           FROM accounts a JOIN parties p ON p.party_id = a.party_id
           WHERE a.account_id = ?""",
        (account_id,),
    ).fetchone()
    if acct is None:
        return None
    out_stats = conn.execute(
        "SELECT COUNT(*) AS n, COALESCE(SUM(amount_minor), 0) AS total "
        "FROM movements WHERE source_account_id = ?",
        (account_id,),
    ).fetchone()
    in_stats = conn.execute(
        "SELECT COUNT(*) AS n, COALESCE(SUM(amount_minor), 0) AS total "
        "FROM movements WHERE destination_account_id = ?",
        (account_id,),
    ).fetchone()
    return {
        **dict(acct),
        "sent_count": out_stats["n"],
        "sent_total_minor": out_stats["total"],
        "received_count": in_stats["n"],
        "received_total_minor": in_stats["total"],
    }


def list_movements(
    conn: sqlite3.Connection,
    account_id: str,
    direction: str = "both",
    since: str | None = None,
    until: str | None = None,
    limit: int = 200,
) -> list[dict]:
    clauses, params = [], []
    if direction == "out":
        clauses.append("source_account_id = ?")
    elif direction == "in":
        clauses.append("destination_account_id = ?")
    else:
        clauses.append("(source_account_id = ? OR destination_account_id = ?)")
        params.append(account_id)
    params.append(account_id)
    if since:
        clauses.append("settled_at >= ?")
        params.append(since)
    if until:
        clauses.append("settled_at <= ?")
        params.append(until)
    sql = (
        "SELECT * FROM movements WHERE " + " AND ".join(clauses)
        + " ORDER BY settled_at LIMIT ?"
    )
    params.append(limit)
    return dicts(conn.execute(sql, params))


def get_party(conn: sqlite3.Connection, party_id: str) -> dict | None:
    party = conn.execute(
        "SELECT * FROM parties WHERE party_id = ?", (party_id,)
    ).fetchone()
    if party is None:
        return None
    result = dict(party)
    result["accounts"] = dicts(conn.execute(
        "SELECT * FROM accounts WHERE party_id = ?", (party_id,)
    ))
    return result


def query_sql(conn: sqlite3.Connection, sql: str) -> str:
    """SELECT-only escape hatch for the LLM. Returns JSON rows."""
    normalized = sql.strip().lstrip("(").strip().upper()
    if not (normalized.startswith("SELECT") or normalized.startswith("WITH")):
        raise ValueError("only SELECT queries are allowed")
    cur = conn.execute(sql)
    rows = dicts(cur)
    if len(rows) > 500:
        rows = rows[:500]
    return json.dumps(rows, default=str)


# --- stats (dashboard) ---

def dataset_stats(conn: sqlite3.Connection) -> dict:
    stats = {}
    for table in ("parties", "accounts", "movements", "alerts"):
        (stats[table],) = conn.execute(
            f"SELECT COUNT(*) FROM {table}"
        ).fetchone()
    rng = conn.execute(
        "SELECT MIN(settled_at), MAX(settled_at) FROM movements"
    ).fetchone()
    stats["first_settled_at"], stats["last_settled_at"] = rng
    return stats
