"""Deterministic pattern detectors -> alerts + alert_movements.

Usage: python -m app.detect

Each detector emits alerts with the exact evidence movement IDs, which is
the contract the evaluation harness (#5) compares to datasets/evaluation/.

Thresholds are module-level constants for easy tuning.
"""

import sqlite3
import uuid
from collections import defaultdict
from datetime import datetime, timedelta

try:
    from app.db import connect, insert_alert
except ImportError:  # running with app/ itself on sys.path (uvicorn api:app)
    from db import connect, insert_alert

# --- tunables ---------------------------------------------------------------
FAN_WINDOW = timedelta(hours=1)
FAN_MIN_COUNTERPARTIES = 6          # planted: 7-9; retail control: 6-8 (intended FP)

CYCLE_MAX_LEN = 6
CYCLE_MAX_SPAN = timedelta(hours=6) # planted: ~0.25h

PASS_MAX_GAP = timedelta(minutes=30)  # planted: 2-4 min
PASS_MIN_RATIO, PASS_MAX_RATIO = 0.80, 1.05
PASS_MIN_AMOUNT_MINOR = 50_000        # BRL 500 de-minimis: trivial flows ignored

CHAIN_MAX_HOP_GAP = timedelta(hours=1)
CHAIN_MIN_RATIO, CHAIN_MAX_RATIO = 0.75, 1.10
CHAIN_MIN_MOVEMENTS = 3               # 2-hop paths are claimed by pass_through

SG_WINDOW = timedelta(hours=1)
SG_MIN_INTERMEDIARIES = 5

SEVERITY_BY_PATTERN = {
    "circular_flow": "high",
    "rapid_pass_through": "high",
    "multi_hop_chain": "high",
    "scatter_gather": "high",
    "fan_in": "medium",
    "fan_out": "medium",
    "self_transfer": "low",
}

TYPOLOGY_BY_PATTERN = {
    "circular_flow": "camadas — fluxo circular",
    "rapid_pass_through": "camadas — repasse rápido de fundos",
    "multi_hop_chain": "camadas — cadeia de transferências multi-hop",
    "scatter_gather": "camadas — dispersão e convergência",
    "fan_in": "coleta — agregação fan-in",
    "fan_out": "distribuição — dispersão fan-out",
    "self_transfer": "camadas — transferências entre contas próprias",
}


def _ts(s: str) -> datetime:
    return datetime.fromisoformat(s)


def _alert_id() -> str:
    return f"al_{uuid.uuid4().hex[:16]}"


def _brl(v: float) -> str:
    return "R$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _emit(conn, pattern, primary_account_id, movs, score, summary):
    movs = sorted(movs, key=lambda m: m["settled_at"])
    n_accounts = len(
        {m["source_account_id"] for m in movs}
        | {m["destination_account_id"] for m in movs}
    )
    insert_alert(
        conn,
        alert_id=_alert_id(),
        pattern=pattern,
        severity=SEVERITY_BY_PATTERN[pattern],
        primary_account_id=primary_account_id,
        window_start=movs[0]["settled_at"],
        window_end=movs[-1]["settled_at"],
        score=score,
        summary=summary,
        movement_ids=[m["movement_id"] for m in movs],
        typology=TYPOLOGY_BY_PATTERN[pattern],
        n_accounts=n_accounts,
        total_amount_minor=sum(m["amount_minor"] for m in movs),
    )


def _load_movements(conn):
    rows = conn.execute(
        "SELECT * FROM movements ORDER BY settled_at"
    ).fetchall()
    return [dict(r) for r in rows]


# --- fan_in / fan_out --------------------------------------------------------

def _fan(conn, movements, direction):
    """direction: 'in' groups by destination (fan_in), 'out' by source."""
    hub_key = "destination_account_id" if direction == "in" else "source_account_id"
    peer_key = "source_account_id" if direction == "in" else "destination_account_id"
    by_hub = defaultdict(list)
    for m in movements:
        by_hub[m[hub_key]].append(m)

    emitted = 0
    for hub, movs in by_hub.items():
        # sliding window over time-sorted movements; merge overlapping
        # qualifying windows into one evidence cluster
        clusters = []  # list of [win_start_idx, win_end_idx_exclusive]
        for i in range(len(movs)):
            peers = set()
            j = i
            while j < len(movs) and _ts(movs[j]["settled_at"]) - _ts(movs[i]["settled_at"]) <= FAN_WINDOW:
                peers.add(movs[j][peer_key])
                j += 1
            if len(peers) >= FAN_MIN_COUNTERPARTIES:
                if clusters and i <= clusters[-1][1]:
                    clusters[-1][1] = max(clusters[-1][1], j)
                else:
                    clusters.append([i, j])
        for lo, hi in clusters:
            ev = movs[lo:hi]
            n_peers = len({m[peer_key] for m in ev})
            score = min(1.0, n_peers / (2 * FAN_MIN_COUNTERPARTIES))
            _emit(
                conn, f"fan_{direction}", hub, ev, score,
                f"{n_peers} contrapartes distintas "
                f"{'convergindo para' if direction == 'in' else 'a partir de'} {hub} "
                f"em janela de {FAN_WINDOW}",
            )
            emitted += 1
    return emitted


# --- circular_flow -----------------------------------------------------------

def detect_circular(conn, movements):
    """Time-ordered DFS: walk out-movements strictly increasing in settled_at;
    a return to the start account within CYCLE_MAX_LEN hops and CYCLE_MAX_SPAN
    is a circular flow."""
    out_by_acct = defaultdict(list)
    for m in movements:
        out_by_acct[m["source_account_id"]].append(m)

    found = {}  # frozenset(accounts) -> movement list
    for start in out_by_acct:
        # stack: (current_acct, path_movements)
        stack = [(start, [])]
        while stack:
            acct, path = stack.pop()
            if len(path) >= CYCLE_MAX_LEN:
                continue
            last_t = _ts(path[-1]["settled_at"]) if path else None
            t0 = _ts(path[0]["settled_at"]) if path else None
            for m in out_by_acct.get(acct, []):
                t = _ts(m["settled_at"])
                if last_t is not None and t <= last_t:
                    continue
                if t0 is not None and t - t0 > CYCLE_MAX_SPAN:
                    continue
                dst = m["destination_account_id"]
                if dst == start and len(path) + 1 >= 3:
                    cycle = path + [m]
                    key = frozenset([start] + [x["source_account_id"] for x in cycle])
                    if key not in found or len(cycle) < len(found[key]):
                        found[key] = cycle
                    continue
                if dst in {x["destination_account_id"] for x in path}:
                    continue
                stack.append((dst, path + [m]))

    for cycle in found.values():
        total = sum(m["amount_minor"] for m in cycle) / 100
        _emit(
            conn, "circular_flow", cycle[0]["source_account_id"], cycle,
            min(1.0, len(cycle) / CYCLE_MAX_LEN),
            f"ciclo de {len(cycle)} saltos retornando à origem, "
            f"~{_brl(total)} circulados",
        )
    return len(found)


# --- rapid_pass_through ------------------------------------------------------

def detect_pass_through(conn, movements):
    """Runs after structural detectors; skips movement pairs already claimed
    by a longer structure (chain/scatter/cycle) to avoid duplicate alerts."""
    claimed = {r[0] for r in conn.execute(
        "SELECT movement_id FROM alert_movements"
    ).fetchall()}

    in_by_acct = defaultdict(list)
    out_by_acct = defaultdict(list)
    for m in movements:
        in_by_acct[m["destination_account_id"]].append(m)
        out_by_acct[m["source_account_id"]].append(m)

    emitted = 0
    for acct, ins in in_by_acct.items():
        outs = out_by_acct.get(acct, [])
        if not outs:
            continue
        for mi in ins:
            ti, ai = _ts(mi["settled_at"]), mi["amount_minor"]
            if ai < PASS_MIN_AMOUNT_MINOR or mi["movement_id"] in claimed:
                continue
            for mo in outs:
                dt = _ts(mo["settled_at"]) - ti
                if dt < timedelta(0) or dt > PASS_MAX_GAP:
                    continue
                ratio = mo["amount_minor"] / ai
                if PASS_MIN_RATIO <= ratio <= PASS_MAX_RATIO:
                    _emit(
                        conn, "rapid_pass_through", acct, [mi, mo], ratio,
                        f"{acct} repassou {ratio:.0%} de "
                        f"{_brl(ai/100)} recebidos em {dt}",
                    )
                    emitted += 1
                    break  # one out-movement per in-movement
    return emitted


# --- multi_hop_chain ---------------------------------------------------------

def detect_chains(conn, movements):
    """Successors: m2 follows m1 if m2.src == m1.dst, m2 settles within
    CHAIN_MAX_HOP_GAP after m1, and amount is roughly preserved.
    DFS for maximal movement-level paths of >= CHAIN_MIN_MOVEMENTS."""
    out_by_acct = defaultdict(list)
    for m in movements:
        out_by_acct[m["source_account_id"]].append(m)

    def successors(m):
        t1, a1 = _ts(m["settled_at"]), m["amount_minor"]
        for m2 in out_by_acct.get(m["destination_account_id"], []):
            dt = _ts(m2["settled_at"]) - t1
            if timedelta(0) < dt <= CHAIN_MAX_HOP_GAP:
                ratio = m2["amount_minor"] / a1
                if CHAIN_MIN_RATIO <= ratio <= CHAIN_MAX_RATIO:
                    yield m2

    best = {}
    for m0 in movements:
        stack = [[m0]]
        while stack:
            path = stack.pop()
            ext = False
            for m2 in successors(path[-1]):
                if m2["movement_id"] in {p["movement_id"] for p in path}:
                    continue
                ext = True
                stack.append(path + [m2])
            if not ext and len(path) >= CHAIN_MIN_MOVEMENTS:
                accts = tuple(p["source_account_id"] for p in path)
                prev = best.get(accts)
                if prev is None or len(path) > len(prev):
                    best[accts] = path

    emitted = 0
    seen_movement_sets = set()
    for path in best.values():
        mset = frozenset(p["movement_id"] for p in path)
        if mset in seen_movement_sets:
            continue
        seen_movement_sets.add(mset)
        _emit(
            conn, "multi_hop_chain", path[0]["source_account_id"], path,
            min(1.0, len(path) / 6),
            f"cadeia aberta de {len(path)} saltos por "
            f"{len({p['destination_account_id'] for p in path})} contas",
        )
        emitted += 1
    return emitted


# --- scatter_gather ----------------------------------------------------------

def detect_scatter_gather(conn, movements):
    """Fan-in leg at dst D (>=SG_MIN distinct senders in SG_WINDOW) where
    >=SG_MIN of those senders share a common recent payer O (fan-out leg)."""
    in_by_acct = defaultdict(list)
    for m in movements:
        in_by_acct[m["destination_account_id"]].append(m)
    out_by_acct = defaultdict(list)
    for m in movements:
        out_by_acct[m["source_account_id"]].append(m)

    emitted = 0
    for dst, ins in in_by_acct.items():
        dst_done = False
        for i in range(len(ins)):
            window = []
            j = i
            while j < len(ins) and _ts(ins[j]["settled_at"]) - _ts(ins[i]["settled_at"]) <= SG_WINDOW:
                window.append(ins[j])
                j += 1
            senders = {m["source_account_id"] for m in window}
            if len(senders) < SG_MIN_INTERMEDIARIES:
                continue
            # which senders were recently paid by a common source O?
            by_origin = defaultdict(list)  # O -> list of (o->s mov, s->d mov)
            for s_m in window:
                s = s_m["source_account_id"]
                t_sd = _ts(s_m["settled_at"])
                for o_m in in_by_acct.get(s, []):
                    dt = t_sd - _ts(o_m["settled_at"])
                    if timedelta(0) < dt <= SG_WINDOW:
                        by_origin[o_m["source_account_id"]].append((o_m, s_m))
            for origin, pairs in by_origin.items():
                if len({p[0]["movement_id"] for p in pairs}) < SG_MIN_INTERMEDIARIES:
                    continue
                ev = [m for pair in pairs for m in pair]
                _emit(
                    conn, "scatter_gather", origin, ev,
                    min(1.0, len(pairs) / 8),
                    f"{origin} dispersou para {len(pairs)} intermediárias "
                    f"convergindo em {dst}",
                )
                emitted += 1
                dst_done = True
                break
            if dst_done:
                break  # one alert per dst is enough for the demo
    return emitted


# --- self_transfer -----------------------------------------------------------

def detect_self_transfer(conn, movements):
    """Both endpoints owned by the same party — funds moved between own
    accounts. Rare in this fixture (3 movements) so every hit is flagged;
    severity low since internal transfers are often legitimate."""
    party_of = {
        r["account_id"]: r["party_id"]
        for r in conn.execute("SELECT account_id, party_id FROM accounts")
    }
    by_party = defaultdict(list)
    for m in movements:
        src_party = party_of.get(m["source_account_id"])
        if src_party is not None and src_party == party_of.get(m["destination_account_id"]):
            by_party[src_party].append(m)

    for party, movs in by_party.items():
        _emit(
            conn, "self_transfer", movs[0]["source_account_id"], movs,
            min(1.0, len(movs) / 3),
            f"titular {party} movimentou fundos entre contas próprias "
            f"({len(movs)} transferência{'s' if len(movs) > 1 else ''})",
        )
    return len(by_party)


# --- runner ------------------------------------------------------------------

DETECTORS = [
    # structural detectors first: pass_through skips movements they claim
    ("circular_flow", detect_circular),
    ("multi_hop_chain", detect_chains),
    ("scatter_gather", detect_scatter_gather),
    ("self_transfer", detect_self_transfer),
    ("rapid_pass_through", detect_pass_through),
    ("fan_in", lambda c, m: _fan(c, m, "in")),
    ("fan_out", lambda c, m: _fan(c, m, "out")),
]


def run(db_path=None) -> None:
    conn = connect(db_path)
    try:
        conn.execute("DELETE FROM alert_movements")
        conn.execute("DELETE FROM alerts")
        movements = _load_movements(conn)
        for name, fn in DETECTORS:
            n = fn(conn, movements)
            print(f"{name}: {n} alerts")
        conn.commit()
        (total,) = conn.execute("SELECT COUNT(*) FROM alerts").fetchone()
        print(f"total alerts: {total}")
    finally:
        conn.close()


if __name__ == "__main__":
    run()
