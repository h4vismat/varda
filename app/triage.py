"""Batch triage: run the LLM investigator over the alert queue.

Usage: python -m app.triage [--pattern PATTERN] [--limit N] [--force] [-v]

The agent persists its own verdict via the insert_assessment tool; this
script drives it per alert and tracks whether a verdict was recorded.
Re-running skips already-assessed alerts unless --force is given.
"""

import argparse
import json
import sys

from dotenv import load_dotenv

from app.db import alert_queue, connect
from app.llm.agent import run as run_agent

load_dotenv()

ASSESS_PROMPT = (
    "Investigate alert {alert_id} ({pattern}, severity {severity}). "
    "Use your tools to gather evidence, then record a verdict via "
    "insert_assessment and finish with a one-line summary."
)


def assess_alert(conn, alert: dict, verbose: bool = False) -> str | None:
    """Run the agent on one alert; return the recorded verdict or None."""
    prompt = ASSESS_PROMPT.format(
        alert_id=alert["alert_id"],
        pattern=alert["pattern"],
        severity=alert["severity"],
    )
    verdict = None
    for ev in run_agent([{"role": "user", "content": prompt}],
                        conn, alert_id=alert["alert_id"]):
        if ev["type"] == "tool_call" and verbose:
            print(f"      -> {ev['name']}({json.dumps(ev['args'])[:80]})")
        elif ev["type"] == "tool_result" and ev["name"] == "insert_assessment":
            try:
                verdict = json.loads(ev["result"]).get("verdict")
            except (json.JSONDecodeError, AttributeError):
                pass
        elif ev["type"] == "error":
            print(f"      !! {ev['text'][:150]}")
    return verdict


def triage(pattern=None, limit=None, force=False, verbose=False) -> int:
    conn = connect()
    alerts = alert_queue(conn, pattern=pattern)
    todo = [a for a in alerts if force or not a["latest_verdict"]]
    if limit:
        todo = todo[:limit]
    print(f"{len(alerts)} alerts, {len(todo)} to assess")

    tally = {"escalate": 0, "dismiss": 0, "inconclusive": 0, "unassessed": 0}
    try:
        for a in todo:
            verdict = assess_alert(conn, a, verbose)
            key = verdict if verdict in tally else "unassessed"
            tally[key] += 1
            print(f"  {a['alert_id']} {a['pattern']:<20} -> {verdict or 'unassessed'}")
    except Exception as e:
        # e.g. OpenAI() raising on a missing API key before any event
        print(f"aborted: {e}", file=sys.stderr)
        return 1
    finally:
        conn.commit()
        conn.close()

    print(f"done: {tally}")
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--pattern", help="only assess alerts of this pattern")
    p.add_argument("--limit", type=int, help="max alerts to assess")
    p.add_argument("--force", action="store_true",
                   help="re-assess alerts that already have a verdict")
    p.add_argument("-v", "--verbose", action="store_true",
                   help="print each tool call as it happens")
    args = p.parse_args()
    sys.exit(triage(pattern=args.pattern, limit=args.limit,
                    force=args.force, verbose=args.verbose))
