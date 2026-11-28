"""Dataset import — a single CSV or a single SQL query fulfilling the
contract, built into a queryable varda.db with detector-generated alerts.

Contract — movements.csv / movements query (extra columns are ignored):

  movement_id, source_account_id, destination_account_id,
  amount_minor (int > 0), currency, settled_at (ISO 8601)

Optional enrichment columns turn derived entities into real ones:

  source_party_id, destination_party_id,
  source_account_type, destination_account_type,
  source_party_tax_number_type, source_party_tax_number,
  destination_party_tax_number_type, destination_party_tax_number

Derivation rules: every endpoint becomes an account (enrichment
party_id/account_type when present, else one derived party per account);
party_ids referenced by enrichment get a party row (tax data when
present, else empty). A bare movements source is a complete, valid
dataset — and an enriched one is a faithful one.

Usage: python -m app.datasets  (prints the contract)
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import sqlite3
from pathlib import Path
from urllib.parse import unquote, urlparse

try:
    from app import appdb
    from app.ingest import SCHEMA
    from app.detect import run as detect_run
except ImportError:  # running with app/ itself on sys.path (uvicorn api:app)
    import appdb
    from ingest import SCHEMA
    from detect import run as detect_run

ROOT = Path(__file__).resolve().parent.parent
DATASETS_DIR = ROOT / "data" / "datasets"
DEFAULT_DB = ROOT / "data" / "varda.db"
MAX_ERRORS = 50

REQUIRED = {
    "movements": ["movement_id", "source_account_id", "destination_account_id",
                  "amount_minor", "currency", "settled_at"],
    "accounts": ["account_id", "party_id", "account_type"],
    "parties": ["party_id", "tax_number_type", "tax_number"],
}
ISO_HINT = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]")

# Optional enrichment columns on a movements row — a single denormalized
# query/CSV can carry the whole contract. Each side may declare the account's
# owner (party_id), account_type, and the party's tax data.
ENRICH_SIDES = ("source", "destination")


def _enrich_cols(side: str) -> tuple[str, str, str, str]:
    return (f"{side}_party_id", f"{side}_account_type",
            f"{side}_party_tax_number_type", f"{side}_party_tax_number")


def slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").strip().lower()).strip("-")
    return s[:40] or "dataset"


def _scoped_slug(name: str, user_id: str | None) -> str:
    """Registry name for a new dataset — suffixed with a user fragment so
    different users can import same-named sources without collisions."""
    slug = slugify(name)
    if user_id:
        slug = f"{slug}-{user_id[4:10]}"
    return slug


def _owned(row, user_id: str | None) -> bool:
    """Shared rows (user_id NULL) are visible/usable by everyone; a row owned
    by someone else is not."""
    return user_id is None or row["user_id"] in (None, user_id)


def _read_csv(raw: bytes, table: str, errors: list[str]) -> list[dict]:
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        errors.append(f"{table}: arquivo não é UTF-8")
        return []
    rows = list(csv.DictReader(io.StringIO(text)))
    if not rows:
        errors.append(f"{table}: CSV vazio ou sem linhas de dados")
        return []
    missing = [c for c in REQUIRED[table] if c not in rows[0]]
    if missing:
        errors.append(f"{table}: colunas obrigatórias ausentes: {', '.join(missing)}")
        return []
    return rows


def _err(errors: list[str], msg: str) -> None:
    if len(errors) < MAX_ERRORS:
        errors.append(msg)


def _validate_movements(rows: list[dict], errors: list[str]) -> list[dict]:
    seen, out = set(), []
    for i, r in enumerate(rows, start=2):  # +1 header
        mid = (r.get("movement_id") or "").strip()
        src = (r.get("source_account_id") or "").strip()
        dst = (r.get("destination_account_id") or "").strip()
        try:
            amt = int(str(r.get("amount_minor") or "").strip())
        except ValueError:
            amt = 0
        cur = (r.get("currency") or "").strip()
        settled = (r.get("settled_at") or "").strip()
        for label, val in (("movement_id", mid), ("source_account_id", src),
                           ("destination_account_id", dst), ("currency", cur),
                           ("settled_at", settled)):
            if not val:
                _err(errors, f"movements:{i}: {label} vazio")
        if amt <= 0:
            _err(errors, f"movements:{i}: amount_minor deve ser inteiro > 0 "
                         f"(recebido {r.get('amount_minor')!r})")
        if settled and not ISO_HINT.match(settled):
            _err(errors, f"movements:{i}: settled_at não parece ISO 8601 ({settled!r})")
        if mid in seen:
            _err(errors, f"movements:{i}: movement_id duplicado {mid!r}")
        seen.add(mid)
        out.append({"movement_id": mid, "source_account_id": src,
                    "destination_account_id": dst, "amount_minor": amt,
                    "currency": cur, "settled_at": settled})
    return out


def _extract_enrichment(rows: list[dict]) -> tuple[dict, dict]:
    """Pull optional per-side enrichment out of raw movement rows (before the
    contract columns are isolated). First non-empty value wins per field.

    Returns (acc_enrich, party_enrich):
      acc_enrich[account_id]   -> {"party_id", "account_type"}
      party_enrich[party_id]   -> {"tax_number_type", "tax_number"}
    """
    acc: dict[str, dict] = {}
    party: dict[str, dict] = {}
    for r in rows:
        for side in ENRICH_SIDES:
            aid = (r.get(f"{side}_account_id") or "").strip()
            pid_c, atype_c, ptt_c, ptn_c = _enrich_cols(side)
            pid = (r.get(pid_c) or "").strip()
            if aid:
                e = acc.setdefault(aid, {"party_id": "", "account_type": ""})
                if pid and not e["party_id"]:
                    e["party_id"] = pid
                at = (r.get(atype_c) or "").strip()
                if at and not e["account_type"]:
                    e["account_type"] = at
            if pid:
                pe = party.setdefault(pid, {"tax_number_type": "", "tax_number": ""})
                tt = (r.get(ptt_c) or "").strip()
                tn = (r.get(ptn_c) or "").strip()
                if tt and not pe["tax_number_type"]:
                    pe["tax_number_type"] = tt
                if tn and not pe["tax_number"]:
                    pe["tax_number"] = tn
    return acc, party


def _derive(movements: list[dict], accounts: list[dict], parties: list[dict],
            acc_enrich: dict | None = None,
            party_enrich: dict | None = None) -> tuple[list[dict], list[dict]]:
    """Fill in accounts/parties so a movements-only upload is a valid graph.
    Enrichment columns (single-query contract) provide real party_id,
    account_type and tax data for derived rows; provided accounts/parties
    always take precedence."""
    acc_enrich = acc_enrich or {}
    party_enrich = party_enrich or {}
    have_acc = {a["account_id"] for a in accounts}
    have_party = {p["party_id"] for p in parties}
    out_acc, out_party = list(accounts), list(parties)

    def ensure_party(pid: str) -> None:
        if pid not in have_party:
            have_party.add(pid)
            pe = party_enrich.get(pid, {})
            out_party.append({"party_id": pid,
                              "tax_number_type": pe.get("tax_number_type", ""),
                              "tax_number": pe.get("tax_number", "")})

    for a in accounts:
        if not a["party_id"]:
            a["party_id"] = acc_enrich.get(a["account_id"], {}).get("party_id") \
                or f"p_{hashlib.sha1(a['account_id'].encode()).hexdigest()[:16]}"
        ensure_party(a["party_id"])

    for m in movements:
        for acc_id in (m["source_account_id"], m["destination_account_id"]):
            if acc_id and acc_id not in have_acc:
                have_acc.add(acc_id)
                e = acc_enrich.get(acc_id, {})
                pid = e.get("party_id") \
                    or f"p_{hashlib.sha1(acc_id.encode()).hexdigest()[:16]}"
                ensure_party(pid)
                out_acc.append({"account_id": acc_id, "party_id": pid,
                                "account_type": e.get("account_type") or "unknown"})
    return out_acc, out_party


def _write_csv(path: Path, table: str, rows: list[dict]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=REQUIRED[table])
        w.writeheader()
        w.writerows(rows)


def _build_db(db_path: Path, dir_path: Path) -> None:
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(SCHEMA)
        for table in ("parties", "accounts", "movements"):
            with open(dir_path / f"{table}.csv", newline="", encoding="utf-8") as f:
                rows = list(csv.DictReader(f))
            cols = REQUIRED[table]
            conn.executemany(
                f"INSERT INTO {table} ({', '.join(cols)}) "
                f"VALUES ({', '.join('?' for _ in cols)})",
                ([r[c] for c in cols] for r in rows))
        conn.commit()
    finally:
        conn.close()


def _register(conn, name: str, path: Path, source: dict, counts: dict,
              user_id: str | None = None) -> None:
    conn.execute(
        "INSERT INTO datasets (name, path, source, n_parties, n_accounts, "
        "n_movements, n_alerts, active, user_id) VALUES (?,?,?,?,?,?,?,0,?)",
        (name, str(path), json.dumps(source), counts["n_parties"],
         counts["n_accounts"], counts["n_movements"], counts["n_alerts"],
         user_id))


def _materialize(conn, slug: str, movements: list[dict], accounts: list[dict],
                 parties: list[dict], source: dict,
                 user_id: str | None = None) -> dict:
    """Write normalized CSVs, build the queryable DB, run detectors, register
    and activate the dataset — per-user (users.dataset) when user_id is set,
    globally otherwise."""
    dir_path = DATASETS_DIR / slug
    db_path = dir_path / "varda.db"
    if conn.execute("SELECT 1 FROM datasets WHERE name=?", (slug,)).fetchone():
        raise ValueError([f"dataset '{slug}' já existe — escolha outro nome"])
    dir_path.mkdir(parents=True, exist_ok=True)
    _write_csv(dir_path / "movements.csv", "movements", movements)
    _write_csv(dir_path / "accounts.csv", "accounts", accounts)
    _write_csv(dir_path / "parties.csv", "parties", parties)
    if db_path.exists():
        db_path.unlink()
    _build_db(db_path, dir_path)

    detect_run(db_path)
    n_alerts = sqlite3.connect(db_path).execute(
        "SELECT COUNT(*) FROM alerts").fetchone()[0]

    counts = {"n_parties": len(parties), "n_accounts": len(accounts),
              "n_movements": len(movements), "n_alerts": n_alerts}
    _register(conn, slug, db_path, source, counts, user_id=user_id)
    n_disabled = _activate(conn, slug, user_id=user_id)
    conn.commit()
    return {"name": slug, "active": True, "schedules_disabled": n_disabled,
            **counts}


def _derive_and_source(kind: str, name: str, raw_movements: list[dict],
                       movements: list[dict], extra: dict) -> tuple[
        list[dict], list[dict], dict]:
    acc_en, party_en = _extract_enrichment(raw_movements)
    accounts, parties = _derive(movements, [], [], acc_en, party_en)
    source = {"kind": kind, "name": name,
              "derived_accounts": sum(1 for a in accounts
                                      if a["account_type"] == "unknown"),
              "enriched_accounts": sum(1 for a in accounts
                                       if a["account_type"] not in ("", "unknown")),
              **extra}
    return accounts, parties, source


def import_dataset(name: str, movements_csv: bytes | None,
                   user_id: str | None = None) -> dict:
    """Validate a movements CSV, build a queryable DB + alerts, register it
    and activate it (disabling schedules bound to the previous dataset).
    With user_id the dataset is owned by — and activated for — that user."""
    slug = _scoped_slug(name, user_id)
    errors: list[str] = []
    if not movements_csv:
        raise ValueError(["movements.csv é obrigatório"])
    raw = _read_csv(movements_csv, "movements", errors)
    movements = _validate_movements(raw, errors)
    if errors:
        raise ValueError(errors)

    accounts, parties, source = _derive_and_source(
        "csv", name, raw, movements, {})
    conn = appdb.ensure_app_db()
    try:
        return _materialize(conn, slug, movements, accounts, parties, source,
                            user_id=user_id)
    finally:
        conn.close()


def _activate(conn, name: str, user_id: str | None = None) -> int:
    """Point the caller's workspace at `name` and disable schedules bound to
    the previous one. Per-user (users.dataset) or global (datasets.active)."""
    if user_id:
        conn.execute("UPDATE users SET dataset=? WHERE user_id=?", (name, user_id))
        cur = conn.execute(
            "UPDATE schedules SET enabled=0 WHERE enabled=1 AND user_id=?",
            (user_id,))
        return cur.rowcount
    conn.execute("UPDATE datasets SET active=0")
    conn.execute("UPDATE datasets SET active=1 WHERE name=?", (name,))
    cur = conn.execute("UPDATE schedules SET enabled=0 WHERE enabled=1")
    return cur.rowcount


# --- sql sources -------------------------------------------------------------

MAX_SQL_ROWS = 500_000


def _connect_sql(dsn: str):
    """Dispatch on DSN scheme -> a DB-API connection. Drivers are lazy imports
    so a missing dependency reports cleanly instead of breaking the app."""
    scheme = (u.scheme or "sqlite").lower() if (u := urlparse(dsn)) else "sqlite"
    if scheme in ("postgres", "postgresql"):
        try:
            import psycopg
        except ImportError:
            raise ValueError(["driver Postgres ausente — instale psycopg "
                              "(pip install 'psycopg[binary]')"])
        return psycopg.connect(dsn)
    if scheme in ("mysql", "mysql+pymysql", "mariadb"):
        try:
            import pymysql
        except ImportError:
            raise ValueError(["driver MySQL ausente — instale pymysql "
                              "(pip install pymysql)"])
        return pymysql.connect(
            host=u.hostname or "localhost", port=u.port or 3306,
            user=unquote(u.username or ""),
            password=unquote(u.password or ""),
            database=u.path.lstrip("/") or None,
            connect_timeout=15, read_timeout=60)
    if scheme in ("sqlite", "sqlite3", "file"):
        path = unquote(u.path or dsn)
        p = Path(path)
        if not p.is_absolute():
            p = (ROOT / path).resolve()
        if not p.exists():
            raise ValueError([f"arquivo sqlite não existe: {p}"])
        return sqlite3.connect(p)
    raise ValueError([f"scheme '{scheme}' não suportado — use postgres://, "
                      "mysql:// ou sqlite:///"])


def _fetch_query(dsn: str, sql: str) -> list[dict]:
    """Run a user query and return rows as dicts with stringified values,
    capped at MAX_SQL_ROWS."""
    conn = _connect_sql(dsn)
    try:
        cur = conn.cursor()
        cur.execute(sql)
        cols = [d[0] for d in cur.description or []]
        rows = cur.fetchmany(MAX_SQL_ROWS + 1)
        if len(rows) > MAX_SQL_ROWS:
            raise ValueError([f"query retornou mais de {MAX_SQL_ROWS:,} linhas "
                              "— refine com WHERE/LIMIT"])
        return [{c: ("" if v is None else str(v)) for c, v in zip(cols, r)}
                for r in rows]
    finally:
        conn.close()


def mask_dsn(dsn: str) -> str:
    """postgres://user:••••@host:5432/db — credentials never leave the server."""
    try:
        u = urlparse(dsn)
        host = u.hostname or ""
        if u.port:
            host += f":{u.port}"
        user = f"{u.username}:••••@" if u.username else ""
        return f"{u.scheme}://{user}{host}{u.path}"
    except Exception:
        return "••••"


def _ingest_sql(name: str, dsn: str, query: str, registry_row=None,
                user_id: str | None = None) -> dict:
    """Shared by import_sql_dataset and refresh_dataset: run the movements
    query, validate, rebuild. registry_row=None creates a new dataset;
    otherwise refreshes in place (name is already the registered slug)."""
    slug = registry_row["name"] if registry_row is not None \
        else _scoped_slug(name, user_id)
    errors: list[str] = []
    raw: list[dict] = []
    try:
        raw = _fetch_query(dsn, query)
    except ValueError as e:
        errors += e.args[0] if e.args else [str(e)]
    except Exception as e:  # noqa: BLE001 — driver errors surfaced verbatim
        errors.append(f"query movements: {e}")
    if not errors:
        if not raw:
            errors.append("a query movements não retornou linhas")
        elif any(c not in raw[0] for c in REQUIRED["movements"]):
            missing = [c for c in REQUIRED["movements"] if c not in raw[0]]
            errors.append(f"query movements: colunas ausentes no resultado: "
                          f"{', '.join(missing)}")
    if errors:
        raise ValueError(errors)

    movements = _validate_movements(raw, errors)
    if errors:
        raise ValueError(errors)

    accounts, parties, source = _derive_and_source(
        "sql", name, raw, movements, {"dsn": dsn, "query": query})
    conn = appdb.ensure_app_db()
    try:
        if registry_row is None:
            return _materialize(conn, slug, movements, accounts, parties, source,
                                user_id=user_id)

        # refresh in place: rebuild the DB, update counts + stored queries
        dir_path = DATASETS_DIR / slug
        db_path = dir_path / "varda.db"
        _write_csv(dir_path / "movements.csv", "movements", movements)
        _write_csv(dir_path / "accounts.csv", "accounts", accounts)
        _write_csv(dir_path / "parties.csv", "parties", parties)
        if db_path.exists():
            db_path.unlink()
        _build_db(db_path, dir_path)
        detect_run(db_path)
        n_alerts = sqlite3.connect(db_path).execute(
            "SELECT COUNT(*) FROM alerts").fetchone()[0]
        counts = {"n_parties": len(parties), "n_accounts": len(accounts),
                  "n_movements": len(movements), "n_alerts": n_alerts}
        conn.execute(
            "UPDATE datasets SET source=?, n_parties=?, n_accounts=?, "
            "n_movements=?, n_alerts=? WHERE name=?",
            (json.dumps(source), counts["n_parties"], counts["n_accounts"],
             counts["n_movements"], counts["n_alerts"], slug))
        conn.commit()
        return {"name": slug, "refreshed": True, **counts}
    finally:
        conn.close()


def import_sql_dataset(name: str, dsn: str, query: str,
                       user_id: str | None = None) -> dict:
    """Create a dataset from a single movements query fulfilling the
    contract (enrichment columns optional)."""
    if not (query or "").strip():
        raise ValueError(["a query movements é obrigatória"])
    return _ingest_sql(name, dsn, query.strip(), user_id=user_id)


def refresh_dataset(name: str, user_id: str | None = None) -> dict:
    """Re-run the stored SQL query and rebuild the dataset in place."""
    conn = appdb.ensure_app_db()
    try:
        row = conn.execute("SELECT * FROM datasets WHERE name=?", (name,)).fetchone()
        if not row or not _owned(row, user_id):
            raise KeyError(name)
        source = json.loads(row["source"] or "{}")
    finally:
        conn.close()
    if source.get("kind") != "sql":
        raise ValueError([f"dataset '{name}' não veio de fonte SQL — "
                          "importe novamente para atualizar"])
    query = source.get("query") or (source.get("queries") or {}).get("movements")
    return _ingest_sql(name, source["dsn"], query, registry_row=row)


def test_connection(dsn: str) -> dict:
    conn = _connect_sql(dsn)
    try:
        cur = conn.cursor()
        cur.execute("SELECT 1")
        cur.fetchone()
        return {"ok": True}
    finally:
        conn.close()


def activate_dataset(name: str, user_id: str | None = None) -> dict:
    conn = appdb.ensure_app_db()
    try:
        row = conn.execute("SELECT * FROM datasets WHERE name=?", (name,)).fetchone()
        if not row or not _owned(row, user_id):
            raise KeyError(name)
        if not Path(row["path"]).exists():
            raise ValueError([f"arquivos do dataset '{name}' não existem mais "
                              f"em {row['path']}"])
        if user_id:
            cur = conn.execute(
                "SELECT dataset FROM users WHERE user_id=?", (user_id,)).fetchone()
            already = cur and cur["dataset"] == name
            n_disabled = 0 if already else _activate(conn, name, user_id=user_id)
        else:
            n_disabled = 0 if row["active"] else _activate(conn, name)
        conn.commit()
        return {"name": name, "active": True, "schedules_disabled": n_disabled}
    finally:
        conn.close()


def purge_dataset_dirs(db_paths: list[str]) -> None:
    """Remove on-disk dataset directories under DATASETS_DIR — post-commit,
    after the registry rows are gone."""
    for db_path in db_paths:
        dir_path = Path(db_path).parent
        if dir_path.is_dir() and DATASETS_DIR in dir_path.parents:
            for p in sorted(dir_path.iterdir()):
                p.unlink()
            dir_path.rmdir()


def delete_dataset(name: str, user_id: str | None = None) -> dict:
    conn = appdb.ensure_app_db()
    try:
        row = conn.execute("SELECT * FROM datasets WHERE name=?", (name,)).fetchone()
        if not row:
            raise KeyError(name)
        if user_id:
            # users can only remove their own datasets, and not the chosen one
            if row["user_id"] != user_id:
                raise KeyError(name)
            cur = conn.execute(
                "SELECT dataset FROM users WHERE user_id=?", (user_id,)).fetchone()
            if cur and cur["dataset"] == name:
                raise ValueError(["ative outro dataset antes de remover este"])
        elif row["active"]:
            raise ValueError(["ative outro dataset antes de remover este"])
        conn.execute("DELETE FROM datasets WHERE name=?", (name,))
        conn.execute("UPDATE users SET dataset=NULL WHERE dataset=?", (name,))
        conn.commit()
    finally:
        conn.close()
    purge_dataset_dirs([row["path"]])
    return {"deleted": name}


def list_datasets(user_id: str | None = None) -> list[dict]:
    conn = appdb.ensure_app_db()
    try:
        chosen = None
        if user_id:
            rows = conn.execute(
                "SELECT * FROM datasets WHERE user_id IS NULL OR user_id=? "
                "ORDER BY created_at", (user_id,)).fetchall()
            r = conn.execute(
                "SELECT dataset FROM users WHERE user_id=?", (user_id,)).fetchone()
            chosen = r["dataset"] if r else None
        else:
            rows = conn.execute(
                "SELECT * FROM datasets ORDER BY created_at").fetchall()
        out = []
        for r in rows:
            source = json.loads(r["source"] or "{}")
            kind = source.get("kind", "builtin" if source.get("builtin") else "csv")
            dsn = source.get("dsn", "")
            active = (r["name"] == chosen) if user_id else bool(r["active"])
            out.append({**dict(r), "kind": kind, "active": int(active),
                        "refreshable": kind == "sql",
                        "dsn_masked": mask_dsn(dsn) if dsn else None,
                        "exists": Path(r["path"]).exists()})
        return out
    finally:
        conn.close()


def register_builtin() -> None:
    """Register the bundled synthetic dataset and make it active when no
    other dataset is — called from ensure_app_db so the registry always
    reflects what's on disk."""
    if not DEFAULT_DB.exists():
        return
    counts = {}
    dconn = sqlite3.connect(DEFAULT_DB)
    try:
        for t in ("parties", "accounts", "movements", "alerts"):
            counts[f"n_{t}"] = dconn.execute(
                f"SELECT COUNT(*) FROM {t}").fetchone()[0]
    finally:
        dconn.close()
    conn = appdb.ensure_app_db()
    try:
        conn.execute(
            "INSERT OR IGNORE INTO datasets (name, path, source, n_parties, "
            "n_accounts, n_movements, n_alerts, active) VALUES (?,?,?,?,?,?,?,0)",
            ("synthetic", str(DEFAULT_DB), json.dumps({"builtin": True}),
             counts["n_parties"], counts["n_accounts"],
             counts["n_movements"], counts["n_alerts"]))
        if not conn.execute("SELECT 1 FROM datasets WHERE active=1").fetchone():
            conn.execute("UPDATE datasets SET active=1 WHERE name='synthetic'")
        conn.commit()
    finally:
        conn.close()


if __name__ == "__main__":
    print(__doc__)
