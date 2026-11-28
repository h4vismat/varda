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


PATTERN_DESCRIPTIONS = {
    "fan_in": "Muitos remetentes convergindo para uma conta numa janela curta — coleta típica de conta-mula.",
    "fan_out": "Uma conta dispersando para muitos recebedores numa janela curta — distribuição/smurfing.",
    "circular_flow": "Fundos circulando por uma cadeia de contas de volta à origem — layering para ocultar a fonte.",
    "rapid_pass_through": "Dinheiro entrando e saindo da conta em minutos, retendo quase nada.",
    "scatter_gather": "Fundos espalhados por intermediários e depois reagrupados — quebra a trilha de auditoria.",
    "multi_hop_chain": "Valor retransmitido por uma cadeia de contas, cada salto repassando a maior parte.",
    "self_transfer": "Movimentações entre contas do mesmo titular — transferências internas ambíguas.",
}


def ensure_db() -> sqlite3.Connection:
    """Connect, building the DB (ingest + detect) on first use."""
    if not DB_PATH.exists():
        from app.ingest import ingest
        from app.detect import run as detect

        ingest()
        detect()
    return connect()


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
    typology: str | None = None,
    n_accounts: int = 0,
    total_amount_minor: int = 0,
) -> None:
    conn.execute(
        """INSERT INTO alerts
           (alert_id, pattern, severity, typology, primary_account_id,
            window_start, window_end, score, n_movements, n_accounts,
            total_amount_minor, summary)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (alert_id, pattern, severity, typology, primary_account_id,
         window_start, window_end, score, len(movement_ids), n_accounts,
         total_amount_minor, summary),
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


def alert_queue(
    conn: sqlite3.Connection,
    pattern: str | None = None,
    severity: str | None = None,
    account_id: str | None = None,
    verdict: str | None = None,
) -> list[dict]:
    """Alerts joined with their latest assessment verdict (if any)."""
    sql = """
        SELECT a.*, s.verdict AS latest_verdict, s.created_at AS assessed_at
        FROM alerts a
        LEFT JOIN (
            SELECT alert_id, verdict, created_at,
                   ROW_NUMBER() OVER (
                       PARTITION BY alert_id ORDER BY created_at DESC, rowid DESC
                   ) AS rn
            FROM assessments
        ) s ON s.alert_id = a.alert_id AND s.rn = 1
        WHERE 1=1
    """
    params: list = []
    if account_id:
        sql += """
            AND EXISTS (
                SELECT 1 FROM alert_movements am
                JOIN movements m ON m.movement_id = am.movement_id
                WHERE am.alert_id = a.alert_id
                  AND (m.source_account_id = ? OR m.destination_account_id = ?)
            )
        """
        params += [account_id, account_id]
    if pattern:
        sql += " AND a.pattern = ?"
        params.append(pattern)
    if severity:
        sql += " AND a.severity = ?"
        params.append(severity)
    if verdict == "unassessed":
        sql += " AND s.verdict IS NULL"
    elif verdict:
        sql += " AND s.verdict = ?"
        params.append(verdict)
    sql += " ORDER BY a.score DESC"
    return dicts(conn.execute(sql, params))


def alert_accounts(conn: sqlite3.Connection, alert_id: str) -> list[dict]:
    """Accounts (with party info) touched by an alert's evidence movements."""
    return dicts(conn.execute(
        """SELECT DISTINCT a.account_id, a.account_type,
                          p.party_id, p.tax_number_type, p.tax_number
           FROM movements m
           JOIN accounts a ON a.account_id IN (m.source_account_id, m.destination_account_id)
           JOIN parties p ON p.party_id = a.party_id
           JOIN alert_movements am ON am.movement_id = m.movement_id
           WHERE am.alert_id = ?""",
        (alert_id,),
    ))


def account_counterparties(
    conn: sqlite3.Connection, account_id: str, limit: int = 10
) -> list[dict]:
    """Top counterparties of an account by total volume."""
    return dicts(conn.execute(
        """SELECT counterparty, COUNT(*) AS n, SUM(amount_minor) AS total_minor
           FROM (
               SELECT source_account_id AS counterparty, amount_minor
               FROM movements WHERE destination_account_id = ?
               UNION ALL
               SELECT destination_account_id, amount_minor
               FROM movements WHERE source_account_id = ?
           )
           GROUP BY counterparty ORDER BY total_minor DESC LIMIT ?""",
        (account_id, account_id, limit),
    ))


def alerts_by_pattern(conn: sqlite3.Connection) -> list[dict]:
    return dicts(conn.execute(
        """SELECT pattern, MIN(typology) AS typology, COUNT(*) AS n,
                  SUM(severity = 'high') AS n_high,
                  SUM(total_amount_minor) AS total_minor
           FROM alerts GROUP BY pattern ORDER BY n DESC, pattern"""
    ))


def alerts_by_severity(conn: sqlite3.Connection) -> list[dict]:
    return dicts(conn.execute(
        "SELECT severity, COUNT(*) AS n FROM alerts GROUP BY severity"
    ))


# --- assessments + notes (written by LLM agent / UI) ---

def insert_assessment(
    conn: sqlite3.Connection,
    assessment_id: str,
    alert_id: str,
    verdict: str,
    typology: str | None = None,
    rationale: str | None = None,
    report_md: str | None = None,
    model: str | None = None,
) -> None:
    conn.execute(
        """INSERT INTO assessments
           (assessment_id, alert_id, verdict, typology, rationale,
            report_md, model)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (assessment_id, alert_id, verdict, typology, rationale,
         report_md, model),
    )


def get_assessments(conn: sqlite3.Connection, alert_id: str) -> list[dict]:
    return dicts(conn.execute(
        "SELECT * FROM assessments WHERE alert_id = ? ORDER BY created_at",
        (alert_id,),
    ))


def latest_assessment(conn: sqlite3.Connection, alert_id: str) -> dict | None:
    row = conn.execute(
        "SELECT * FROM assessments WHERE alert_id = ? "
        "ORDER BY created_at DESC, rowid DESC LIMIT 1",
        (alert_id,),
    ).fetchone()
    return dict(row) if row else None


def insert_note(
    conn: sqlite3.Connection,
    note_id: str,
    alert_id: str,
    author: str | None,
    body: str,
) -> None:
    conn.execute(
        "INSERT INTO notes (note_id, alert_id, author, body) VALUES (?, ?, ?, ?)",
        (note_id, alert_id, author, body),
    )


def list_notes(conn: sqlite3.Connection, alert_id: str) -> list[dict]:
    return dicts(conn.execute(
        "SELECT * FROM notes WHERE alert_id = ? ORDER BY created_at",
        (alert_id,),
    ))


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
        "SELECT MIN(settled_at), MAX(settled_at), SUM(amount_minor) FROM movements"
    ).fetchone()
    stats["first_settled_at"], stats["last_settled_at"], stats["volume_minor"] = rng
    return stats
