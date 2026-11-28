"""Load datasets/data/*.csv into data/varda.db.

Usage: python -m app.ingest
"""

import csv
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATASET_DIR = ROOT / "datasets" / "data"
DB_PATH = ROOT / "data" / "varda.db"

SCHEMA = """
CREATE TABLE parties (
    party_id        TEXT PRIMARY KEY,
    tax_number_type TEXT NOT NULL,
    tax_number      TEXT NOT NULL
);

CREATE TABLE accounts (
    account_id   TEXT PRIMARY KEY,
    party_id     TEXT NOT NULL REFERENCES parties(party_id),
    account_type TEXT NOT NULL
);
CREATE INDEX idx_accounts_party ON accounts(party_id);

CREATE TABLE movements (
    movement_id            TEXT PRIMARY KEY,
    source_account_id      TEXT NOT NULL REFERENCES accounts(account_id),
    destination_account_id TEXT NOT NULL REFERENCES accounts(account_id),
    amount_minor           INTEGER NOT NULL CHECK (amount_minor > 0),
    currency               TEXT NOT NULL,
    settled_at             TEXT NOT NULL
);
CREATE INDEX idx_movements_source ON movements(source_account_id);
CREATE INDEX idx_movements_dest ON movements(destination_account_id);
CREATE INDEX idx_movements_settled ON movements(settled_at);

CREATE TABLE alerts (
    alert_id           TEXT PRIMARY KEY,
    pattern            TEXT NOT NULL,
    severity           TEXT NOT NULL,
    typology           TEXT,
    primary_account_id TEXT REFERENCES accounts(account_id),
    window_start       TEXT,
    window_end         TEXT,
    score              REAL,
    n_movements        INTEGER NOT NULL DEFAULT 0,
    n_accounts         INTEGER NOT NULL DEFAULT 0,
    total_amount_minor INTEGER NOT NULL DEFAULT 0,
    summary            TEXT,
    created_at         TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX idx_alerts_pattern ON alerts(pattern);

CREATE TABLE alert_movements (
    alert_id    TEXT NOT NULL REFERENCES alerts(alert_id),
    movement_id TEXT NOT NULL REFERENCES movements(movement_id),
    PRIMARY KEY (alert_id, movement_id)
);
CREATE INDEX idx_alert_movements_movement ON alert_movements(movement_id);

CREATE TABLE assessments (
    assessment_id TEXT PRIMARY KEY,
    alert_id      TEXT NOT NULL REFERENCES alerts(alert_id),
    verdict       TEXT NOT NULL CHECK (verdict IN ('escalate', 'dismiss', 'inconclusive')),
    typology      TEXT,
    rationale     TEXT,
    report_md     TEXT,
    model         TEXT,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX idx_assessments_alert ON assessments(alert_id);

CREATE TABLE notes (
    note_id    TEXT PRIMARY KEY,
    alert_id   TEXT NOT NULL REFERENCES alerts(alert_id),
    author     TEXT,
    body       TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX idx_notes_alert ON notes(alert_id);
"""

# Load order matters: FK targets first.
TABLES = [
    ("parties", "parties.csv"),
    ("accounts", "accounts.csv"),
    ("movements", "movements.csv"),
]

EXPECTED_COUNTS = {"parties": 400, "accounts": 440, "movements": 19932}


def load_csv(conn: sqlite3.Connection, table: str, csv_path: Path) -> int:
    with open(csv_path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    cols = rows[0].keys()
    placeholders = ", ".join("?" for _ in cols)
    conn.executemany(
        f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({placeholders})",
        ([r[c] for c in cols] for r in rows),
    )
    return len(rows)


def ingest(db_path: Path = DB_PATH, dataset_dir: Path = DATASET_DIR) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()

    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(SCHEMA)
        for table, filename in TABLES:
            n = load_csv(conn, table, dataset_dir / filename)
            print(f"{table}: loaded {n} rows")
        conn.commit()

        for table, expected in EXPECTED_COUNTS.items():
            (actual,) = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()
            status = "ok" if actual == expected else f"EXPECTED {expected}"
            print(f"verify {table}: {actual} rows {status}")
            if actual != expected:
                raise SystemExit(f"ingest failed: {table} count mismatch")

        # Integrity spot-check: no orphan movement endpoints.
        (orphans,) = conn.execute(
            """SELECT COUNT(*) FROM movements m
               LEFT JOIN accounts a ON a.account_id = m.source_account_id
               WHERE a.account_id IS NULL"""
        ).fetchone()
        print(f"verify orphan sources: {orphans}")
    finally:
        conn.close()
    print(f"done -> {db_path}")


if __name__ == "__main__":
    ingest()
