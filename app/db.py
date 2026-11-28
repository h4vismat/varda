"""Shared SQLite helpers used by detectors, UI pages, and LLM tools."""

import json
import sqlite3
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "varda.db"


def _appdb():
    try:
        from app import appdb  # noqa: PLC0415
    except ImportError:
        try:
            import appdb  # noqa: PLC0415
        except ImportError:
            return None
    return appdb


def active_db_path(user_id: str | None = None) -> Path:
    """Path of the currently active dataset's DB. With a signed-in user that's
    the dataset they picked (users.dataset, resolved against their own +
    shared registry rows); otherwise the registry's global active row — the
    bundled synthetic DB when neither exists on disk."""
    appdb = _appdb()
    if appdb is None:
        return DB_PATH
    try:
        conn = appdb.ensure_app_db()
        try:
            if user_id:
                row = conn.execute(
                    "SELECT dataset FROM users WHERE user_id = ?", (user_id,)
                ).fetchone()
                ds = row["dataset"] if row else None
                if ds:
                    r = conn.execute(
                        "SELECT path FROM datasets WHERE name = ? "
                        "AND (user_id = ? OR user_id IS NULL)", (ds, user_id),
                    ).fetchone()
                    if r:
                        p = Path(r["path"])
                        if p.exists():
                            return p
            row = conn.execute(
                "SELECT path FROM datasets WHERE active=1").fetchone()
            if row:
                p = Path(row["path"])
                if p.exists():
                    return p
        finally:
            conn.close()
    except Exception:
        pass
    return DB_PATH


def dataset_db_path(name: str | None) -> Path | None:
    """Registry path for a named dataset (any owner), when it exists on disk."""
    if not name:
        return None
    appdb = _appdb()
    if appdb is None:
        return None
    try:
        conn = appdb.ensure_app_db()
        try:
            row = conn.execute(
                "SELECT path FROM datasets WHERE name = ?", (name,)).fetchone()
        finally:
            conn.close()
    except Exception:
        return None
    if row:
        p = Path(row["path"])
        if p.exists():
            return p
    return None


def dataset_for_user(conn, user_id: str | None) -> str | None:
    """Name of the dataset a signed-in user picked in onboarding (None for
    the shared/global workspace)."""
    if not user_id:
        return None
    row = conn.execute(
        "SELECT dataset FROM users WHERE user_id = ?", (user_id,)).fetchone()
    return row["dataset"] if row else None


def connect(db_path: Path | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path or active_db_path())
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


def ensure_db(
    dataset: str | None = None,
    user_id: str | None = None,
) -> sqlite3.Connection:
    """Connect to a dataset DB — a pinned dataset name (as stored on
    investigations/schedules), else the user's chosen source, else the global
    active one — building the bundled synthetic DB on first use."""
    path = dataset_db_path(dataset) or active_db_path(user_id)
    if not path.exists():
        try:
            from app.ingest import ingest
            from app.detect import run as detect
        except ImportError:
            from ingest import ingest
            from detect import run as detect

        ingest()
        detect()
    return connect(path)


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


# --- network exploration (explorer page / api) ---

def ego_network(
    conn: sqlite3.Connection,
    center: str,
    depth: int = 2,
    direction: str = "both",
    since: str | None = None,
    until: str | None = None,
    max_edges: int = 500,
) -> dict:
    """Aggregated ego-subgraph around an account.

    Nodes carry party/type metadata; edges are collapsed to
    (src, dst, n_movements, total_amount_minor, first, last) so heavy
    corridors are readable. direction: out|in|both.
    """
    if direction not in ("out", "in", "both"):
        raise ValueError("direction must be out|in|both")
    since = since or "0000"
    until = until or "9999"

    reach = dicts(conn.execute(
        """WITH RECURSIVE reach(node, depth) AS (
               SELECT ? AS node, 0 AS depth
               UNION
               SELECT CASE WHEN m.source_account_id = r.node
                           THEN m.destination_account_id
                           ELSE m.source_account_id END,
                      r.depth + 1
               FROM reach r
               JOIN movements m ON (
                   (m.source_account_id = r.node AND ? IN ('out', 'both'))
                   OR (m.destination_account_id = r.node AND ? IN ('in', 'both'))
               ) AND m.settled_at BETWEEN ? AND ?
               WHERE r.depth < ?
           )
           SELECT node, MIN(depth) AS depth FROM reach GROUP BY node""",
        (center, direction, direction, since, until, depth),
    ))
    nodes_meta = {r["node"]: r["depth"] for r in reach}
    if len(nodes_meta) <= 1:
        return {"center": center, "nodes": [], "edges": []}

    placeholders = ",".join("?" for _ in nodes_meta)
    edges = dicts(conn.execute(
        f"""SELECT source_account_id AS src, destination_account_id AS dst,
                   COUNT(*) AS n_movements, SUM(amount_minor) AS total_minor,
                   MIN(settled_at) AS first_at, MAX(settled_at) AS last_at
            FROM movements
            WHERE source_account_id IN ({placeholders})
              AND destination_account_id IN ({placeholders})
              AND settled_at BETWEEN ? AND ?
            GROUP BY src, dst
            ORDER BY total_minor DESC""",
        (*nodes_meta, *nodes_meta, since, until),
    ))
    if len(edges) > max_edges:
        edges = edges[:max_edges]

    volumes = defaultdict(lambda: {"in_minor": 0, "out_minor": 0})
    for e in edges:
        volumes[e["dst"]]["in_minor"] += e["total_minor"]
        volumes[e["src"]]["out_minor"] += e["total_minor"]

    alert_accounts = {r[0] for r in conn.execute(
        "SELECT DISTINCT primary_account_id FROM alerts WHERE primary_account_id IS NOT NULL"
    )}
    nodes = dicts(conn.execute(
        f"""SELECT a.account_id, a.account_type, a.party_id
            FROM accounts a WHERE a.account_id IN ({placeholders})""",
        tuple(nodes_meta),
    ))
    for n in nodes:
        n["depth"] = nodes_meta[n["account_id"]]
        n.update(volumes[n["account_id"]])
        n["in_alert"] = n["account_id"] in alert_accounts

    return {"center": center, "nodes": nodes, "edges": edges}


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
