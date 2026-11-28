"""Recurring investigations: poll the schedules table and fire due runs.

Runs on a daemon thread inside the API process — no external cron needed.
Each due schedule is claimed (next_run_at pushed forward) BEFORE the run
launches, so a crash mid-run never double-fires.
"""
from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone

try:
    from app import appdb
    from app.integrations import mentions
except ImportError:  # running with app/ itself on sys.path (uvicorn api:app)
    import appdb
    from integrations import mentions

POLL_SECONDS = 15

_state = {"thread": None, "stop": threading.Event()}


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def run_due(now: datetime | None = None) -> int:
    """Launch one investigation per enabled schedule that is due.
    Returns the number of runs launched."""
    now = now or datetime.now(timezone.utc)
    conn = appdb.ensure_app_db()
    try:
        due = appdb.due_schedules(conn)
    finally:
        conn.close()

    launched = 0
    for sched in due:
        # claim the slot first — a crash mid-run must not re-fire
        conn = appdb.ensure_app_db()
        try:
            appdb.update_schedule(
                conn, sched["schedule_id"],
                next_run_at=_iso(now + timedelta(seconds=sched["interval_seconds"])),
                last_run_at=_iso(now),
            )
            conn.commit()
        finally:
            conn.close()
        try:
            inv_id = mentions.start_scheduled_run(sched)
            conn = appdb.ensure_app_db()
            try:
                appdb.update_schedule(
                    conn, sched["schedule_id"], last_investigation_id=inv_id)
                conn.commit()
            finally:
                conn.close()
        except Exception:
            pass  # run failure is recorded on the schedule's next attempt
        launched += 1
    return launched


def _loop(stop: threading.Event) -> None:
    while not stop.wait(POLL_SECONDS):
        try:
            run_due()
        except Exception:
            pass  # transient DB error — retry next tick


def ensure_running() -> bool:
    """Start the scheduler thread (idempotent). Always desired on."""
    if _state["thread"] is not None and _state["thread"].is_alive():
        return True
    _state["stop"] = threading.Event()
    t = threading.Thread(
        target=_loop, args=(_state["stop"],), daemon=True, name="varda-scheduler")
    t.start()
    _state["thread"] = t
    return True


def status() -> dict:
    running = _state["thread"] is not None and _state["thread"].is_alive()
    return {"scheduler_running": running}
