"""Evaluate detected alerts against datasets/evaluation/ ground truth.

Usage: python -m app.evaluate

Matching: each alert is matched to the case with the highest Jaccard overlap
on movement IDs (>= MATCH_THRESHOLD to count as a match). Controls are scored
separately — they are intended-context false positives. Alerts matching no
labeled case are "unlabeled" (background motifs), not hard false positives.
"""

import csv
import json
from collections import defaultdict
from pathlib import Path

from app.db import DB_PATH, connect

ROOT = Path(__file__).resolve().parent.parent
EVAL_DIR = ROOT / "datasets" / "evaluation"
REPORT_PATH = ROOT / "data" / "eval_report.json"

MATCH_THRESHOLD = 0.5  # Jaccard overlap to count alert<->case as a match


def load_ground_truth():
    cases = {}
    for r in csv.DictReader(open(EVAL_DIR / "cases.csv")):
        cases[r["case_id"]] = {
            "pattern": r["pattern"],
            "scenario_class": r["scenario_class"],
            "movements": set(),
        }
    for r in csv.DictReader(open(EVAL_DIR / "case_movements.csv")):
        cases[r["case_id"]]["movements"].add(r["movement_id"])
    return cases


def jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def evaluate() -> dict:
    conn = connect()
    cases = load_ground_truth()

    alerts = []
    for row in conn.execute("SELECT * FROM alerts").fetchall():
        movs = {r[0] for r in conn.execute(
            "SELECT movement_id FROM alert_movements WHERE alert_id = ?",
            (row["alert_id"],),
        )}
        alerts.append({**dict(row), "movements": movs})
    conn.close()

    # best-match each alert to a case
    alert_matches = {}   # alert_id -> (case_id, score)
    for a in alerts:
        best, best_score = None, 0.0
        for cid, c in cases.items():
            s = jaccard(a["movements"], c["movements"])
            if s > best_score:
                best, best_score = cid, s
        if best and best_score >= MATCH_THRESHOLD:
            alert_matches[a["alert_id"]] = (best, best_score)

    # case-level recovery: fraction of each case's movements covered by
    # the union of movements of alerts matched to it
    case_hits = defaultdict(set)
    for a in alerts:
        match = alert_matches.get(a["alert_id"])
        if match:
            case_hits[match[0]] |= a["movements"]

    per_case = []
    for cid, c in cases.items():
        covered = case_hits.get(cid, set())
        recall = len(covered & c["movements"]) / len(c["movements"])
        per_case.append({
            "case_id": cid,
            "pattern": c["pattern"],
            "scenario_class": c["scenario_class"],
            "movements": len(c["movements"]),
            "covered": len(covered & c["movements"]),
            "recall": round(recall, 3),
            "detected": recall >= MATCH_THRESHOLD,
        })

    # movement-level precision/recall per pattern (planted only)
    per_pattern = defaultdict(lambda: {"tp": 0, "fp": 0, "fn": 0})
    labeled_movs = {}  # movement_id -> case
    for cid, c in cases.items():
        for m in c["movements"]:
            labeled_movs[m] = cid

    for a in alerts:
        match = alert_matches.get(a["alert_id"])
        pat = a["pattern"]
        if match and cases[match[0]]["scenario_class"] == "planted_alert":
            tp = len(a["movements"] & cases[match[0]]["movements"])
            fp = len(a["movements"] - cases[match[0]]["movements"])
            per_pattern[pat]["tp"] += tp
            per_pattern[pat]["fp"] += fp
        elif match is None:
            per_pattern[pat]["fp"] += len(a["movements"])
    for cid, c in cases.items():
        if c["scenario_class"] != "planted_alert":
            continue
        uncovered = c["movements"] - case_hits.get(cid, set())
        per_pattern[c["pattern"]]["fn"] += len(uncovered)

    pattern_report = {}
    for pat, m in sorted(per_pattern.items()):
        p = m["tp"] / (m["tp"] + m["fp"]) if m["tp"] + m["fp"] else 0
        r = m["tp"] / (m["tp"] + m["fn"]) if m["tp"] + m["fn"] else 0
        pattern_report[pat] = {"precision": round(p, 3), "recall": round(r, 3), **m}

    n_detected = sum(
        1 for c in per_case
        if c["detected"] and c["scenario_class"] == "planted_alert"
    )
    n_planted = sum(1 for c in per_case if c["scenario_class"] == "planted_alert")
    control_fps = sum(
        1 for c in per_case
        if c["detected"] and c["scenario_class"] == "benign_control"
    )
    n_controls = sum(1 for c in per_case if c["scenario_class"] == "benign_control")

    report = {
        "summary": {
            "alerts_total": len(alerts),
            "alerts_matched": len(alert_matches),
            "alerts_unlabeled": len(alerts) - len(alert_matches),
            "planted_cases_detected": n_detected,
            "planted_cases_total": n_planted,
            "control_cases_flagged": control_fps,
            "control_cases_total": n_controls,
        },
        "per_pattern": pattern_report,
        "per_case": sorted(per_case, key=lambda c: (c["pattern"], c["case_id"])),
    }
    REPORT_PATH.write_text(json.dumps(report, indent=2))
    return report


def print_report(r: dict) -> None:
    s = r["summary"]
    print(f"alerts: {s['alerts_total']} "
          f"({s['alerts_matched']} matched, {s['alerts_unlabeled']} unlabeled)")
    print(f"planted cases detected: {s['planted_cases_detected']}/{s['planted_cases_total']}")
    print(f"control cases flagged:  {s['control_cases_flagged']}/{s['control_cases_total']}")
    print(f"\n{'pattern':<22} {'prec':>6} {'rec':>6} {'tp':>5} {'fp':>5} {'fn':>5}")
    for pat, m in r["per_pattern"].items():
        print(f"{pat:<22} {m['precision']:>6.3f} {m['recall']:>6.3f} "
              f"{m['tp']:>5} {m['fp']:>5} {m['fn']:>5}")
    missed = [c for c in r["per_case"] if c["scenario_class"] == "planted_alert" and not c["detected"]]
    if missed:
        print("\nmissed planted cases:")
        for c in missed:
            print(f"  {c['case_id']} {c['pattern']} covered {c['covered']}/{c['movements']}")
    print(f"\nreport -> {REPORT_PATH}")


if __name__ == "__main__":
    print_report(evaluate())
