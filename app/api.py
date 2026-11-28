"""FastAPI backend for the Varda React dashboard.

Run:  .venv/bin/uvicorn api:app --reload --port 8000   (from the app/ dir)
"""
from __future__ import annotations

import asyncio
import json
import os
import queue
import sys
import threading
import urllib.parse
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse
from pydantic import BaseModel

sys.path.insert(0, str(Path(__file__).resolve().parent))

import appdb
import auth
import datasets
import db
from integrations import mentions, notify, oauth, scheduler, socket_mode
from integrations import settings as integ
from llm.agent import run as run_agent
from llm import investigate

load_dotenv(Path(__file__).resolve().parent.parent / ".env")


@asynccontextmanager
async def lifespan(_app):
    conn = appdb.ensure_app_db()
    integ.bootstrap_env(conn)  # .env / fly secrets -> settings table
    conn.close()
    datasets.register_builtin()  # bundled synthetic DB appears in the registry
    try:
        socket_mode.ensure_running()
    except Exception:
        pass  # websocket-client missing or tokens bad — HTTP hooks still work
    try:
        scheduler.ensure_running()
    except Exception:
        pass  # recurring investigations unavailable, but everything else works
    yield


app = FastAPI(title="Varda API", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# --- auth gate ---
# Public API surface: sign-in itself, Slack webhooks/OAuth (they come from
# Slack's servers, not the browser). Everything else needs a session when a
# sign-in provider is configured; without providers the app stays open.
AUTH_OPEN_PREFIXES = ("/api/auth/", "/api/hooks/", "/api/oauth/", "/api/slack/")
# signed-in but not yet onboarded: only data-source management is reachable
ONBOARDING_PREFIXES = ("/api/auth/", "/api/onboarding", "/api/datasets")


@app.middleware("http")
async def auth_gate(request: Request, call_next):
    path = request.url.path
    if not path.startswith("/api/") or path.startswith(AUTH_OPEN_PREFIXES):
        return await call_next(request)
    conn = appdb.ensure_app_db()
    try:
        settings = appdb.all_settings(conn)
        if not auth.auth_enabled(settings):
            return await call_next(request)  # open local mode
        user = appdb.get_session_user(conn, auth.session_token(request))
    finally:
        conn.close()
    if user is None:
        return JSONResponse({"error": "auth_required"}, status_code=401)
    request.state.user = user
    if not user["onboarded"] and not path.startswith(ONBOARDING_PREFIXES):
        return JSONResponse({"error": "onboarding_required"}, status_code=428)
    return await call_next(request)


def _uid(request: Request) -> str | None:
    user = getattr(request.state, "user", None)
    return user["user_id"] if user else None


def _data_conn(request: Request):
    """Analytics DB for the requesting user's chosen data source (or the
    global active dataset when auth is off)."""
    return db.ensure_db(user_id=_uid(request))


def _spa_url(path: str) -> str:
    # The SPA serves its own routes; in dev (no dist build) the vite server
    # owns the frontend, so bounce there instead of a 404 on the API port.
    base = "" if DIST.exists() else "http://localhost:5173"
    return f"{base}{path}"


def _spa_redirect(path: str, **params) -> RedirectResponse:
    q = f"?{urllib.parse.urlencode(params)}" if params else ""
    return RedirectResponse(f"{_spa_url(path)}{q}")


# --- sign-in (Google/GitHub OAuth + dev bypass) ---

@app.get("/api/auth/me")
def auth_me(request: Request):
    conn = appdb.ensure_app_db()
    try:
        settings = appdb.all_settings(conn)
        base = auth.resolve_base_url(request, settings)
        user = appdb.get_session_user(conn, auth.session_token(request))
        return {
            "auth_enabled": auth.auth_enabled(settings),
            "providers": auth.configured_providers(settings),
            "dev_login": auth.dev_login_enabled(settings, base),
            "authenticated": user is not None,
            "onboarded": bool(user and user["onboarded"]),
            "dataset": (user or {}).get("dataset"),
            "slack": {
                "configured": bool(settings.get("slack_client_id")),
                "team": ((appdb.list_slack_installations(conn) or [{}])[0].get("team_name")
                         or settings.get("slack_team_name") or None),
            },
            "user": user and {
                "name": user["name"], "email": user["email"],
                "avatar_url": user["avatar_url"], "provider": user["provider"],
            },
        }
    finally:
        conn.close()


@app.get("/api/auth/{provider}/start")
def auth_start(provider: str, request: Request):
    if provider not in auth.PROVIDERS:
        raise HTTPException(404, "unknown provider")
    conn = appdb.ensure_app_db()
    try:
        settings = appdb.all_settings(conn)
        base = auth.resolve_base_url(request, settings)
        client_id = settings.get(auth.PROVIDERS[provider]["client_id"], "")
        if not client_id:
            return _spa_redirect("/login", error=f"{provider}_not_configured")
        state = appdb.create_oauth_state(conn, provider)
        conn.commit()
        return RedirectResponse(auth.authorize_url(provider, client_id, base, state))
    finally:
        conn.close()


@app.get("/api/auth/{provider}/callback")
def auth_callback(provider: str, request: Request, code: str | None = None,
                  state: str = "", error: str | None = None):
    if provider not in auth.PROVIDERS:
        raise HTTPException(404, "unknown provider")
    conn = appdb.ensure_app_db()
    try:
        settings = appdb.all_settings(conn)
        base = auth.resolve_base_url(request, settings)
        if error:
            return _spa_redirect("/login", error=f"{provider}: {error}")
        if not code or not state:
            return _spa_redirect("/login", error="missing_code")
        if not appdb.pop_oauth_state(conn, provider, state):
            conn.commit()
            return _spa_redirect("/login", error="invalid_state")
        try:
            profile = auth.exchange_code(provider, settings, code, base)
        except Exception as e:  # noqa: BLE001 — surface provider errors on /login
            return _spa_redirect("/login", error=f"{provider}: {e}")
        user_id = appdb.upsert_user(
            conn, provider, profile["sub"], profile.get("email"),
            profile.get("name"), profile.get("avatar_url"))
        token = appdb.create_session(conn, user_id)
        conn.commit()
    finally:
        conn.close()
    resp = RedirectResponse(_spa_url("/"))
    auth.set_session_cookie(resp, token, base)
    return resp


@app.post("/api/auth/dev")
def auth_dev(request: Request):
    """Local dev bypass: a session for a synthetic 'Dev Local' user."""
    conn = appdb.ensure_app_db()
    try:
        settings = appdb.all_settings(conn)
        base = auth.resolve_base_url(request, settings)
        if not auth.dev_login_enabled(settings, base):
            raise HTTPException(403, "dev login disabled")
        user_id = appdb.upsert_user(conn, "dev", "dev", None, "Dev Local", None)
        token = appdb.create_session(conn, user_id)
        conn.commit()
    finally:
        conn.close()
    resp = JSONResponse({"ok": True})
    auth.set_session_cookie(resp, token, base)
    return resp


@app.post("/api/auth/logout")
def auth_logout(request: Request):
    conn = appdb.ensure_app_db()
    try:
        appdb.delete_session(conn, auth.session_token(request))
        conn.commit()
    finally:
        conn.close()
    resp = JSONResponse({"ok": True})
    auth.clear_session_cookie(resp)
    return resp


@app.delete("/api/auth/account")
def auth_delete_account(request: Request):
    """Delete the signed-in user's account and all their data — imported
    datasets, investigations, schedules, sessions. Shared rows (user_id
    NULL, e.g. Slack-triggered investigations) are kept."""
    conn = appdb.ensure_app_db()
    try:
        user = appdb.get_session_user(conn, auth.session_token(request))
        if user is None:
            raise HTTPException(401, "not signed in")
        dataset_paths = appdb.delete_user(conn, user["user_id"])
        conn.commit()
    finally:
        conn.close()
    datasets.purge_dataset_dirs(dataset_paths)
    resp = JSONResponse({"ok": True})
    auth.clear_session_cookie(resp)
    return resp


class OnboardingRequest(BaseModel):
    mode: str                    # sandbox | sql
    name: str | None = None
    dsn: str | None = None
    query: str | None = None


@app.post("/api/onboarding")
def onboarding(req: OnboardingRequest, request: Request):
    """Pick the workspace's data source: the bundled synthetic sandbox, or a
    SQL source imported on the spot. Sets users.dataset + onboarded=1."""
    uid = _uid(request)
    if uid is None:
        raise HTTPException(
            400, "onboarding requires sign-in — auth is disabled on this instance")
    if req.mode == "sql":
        if not (req.name and req.name.strip() and req.dsn and req.dsn.strip()
                and req.query and req.query.strip()):
            raise HTTPException(400, "name, dsn and query are required")
        try:
            result = datasets.import_sql_dataset(
                req.name.strip(), req.dsn.strip(), req.query.strip(), user_id=uid)
        except ValueError as e:
            raise HTTPException(422, {"errors": e.args[0] if e.args else str(e)})
        conn = appdb.ensure_app_db()
        try:
            appdb.update_user(conn, uid, onboarded=1)
            conn.commit()
        finally:
            conn.close()
        return {"ok": True, **result}
    if req.mode == "sandbox":
        db.ensure_db()               # build the bundled synthetic DB on first use
        datasets.register_builtin()  # make sure it's in the registry
        conn = appdb.ensure_app_db()
        try:
            appdb.update_user(conn, uid, dataset="synthetic", onboarded=1)
            conn.commit()
        finally:
            conn.close()
        return {"ok": True, "dataset": "synthetic"}
    raise HTTPException(400, "mode must be sandbox|sql")


class ChatRequest(BaseModel):
    messages: list[dict]
    alert_id: str | None = None
    sar: bool = False


@app.get("/api/stats")
def stats(request: Request):
    conn = _data_conn(request)
    s = db.dataset_stats(conn)
    by_pattern = {r["pattern"]: r for r in db.alerts_by_pattern(conn)}
    patterns = [
        {
            "pattern": p,
            "description": desc,
            "typology": by_pattern.get(p, {}).get("typology"),
            "alerts": by_pattern.get(p, {}).get("n", 0),
            "n_high": by_pattern.get(p, {}).get("n_high", 0),
            "total_minor": by_pattern.get(p, {}).get("total_minor", 0),
        }
        for p, desc in db.PATTERN_DESCRIPTIONS.items()
    ]
    severity = {r["severity"]: r["n"] for r in db.alerts_by_severity(conn)}
    return {**s, "patterns": patterns, "severity": severity}


@app.get("/api/alerts")
def alerts(
    request: Request,
    pattern: str | None = None,
    severity: str | None = None,
    account: str | None = None,
    verdict: str | None = None,
):
    conn = _data_conn(request)
    return db.alert_queue(
        conn, pattern=pattern, severity=severity, account_id=account, verdict=verdict
    )


@app.get("/api/accounts/{account_id}")
def account_detail(account_id: str, request: Request):
    conn = _data_conn(request)
    acct = db.account_summary(conn, account_id)
    if not acct:
        raise HTTPException(404, "account not found")
    acct["top_counterparties"] = db.account_counterparties(conn, account_id)
    acct["recent_movements"] = db.list_movements(conn, account_id, limit=50)
    return acct


class AssessmentRequest(BaseModel):
    verdict: str
    typology: str | None = None
    rationale: str | None = None


@app.post("/api/alerts/{alert_id}/assessments", status_code=201)
def add_assessment(alert_id: str, req: AssessmentRequest, request: Request):
    if req.verdict not in ("escalate", "dismiss", "inconclusive"):
        raise HTTPException(400, "verdict must be escalate|dismiss|inconclusive")
    conn = _data_conn(request)
    if not db.get_alert(conn, alert_id):
        raise HTTPException(404, "alert not found")
    assessment_id = f"s_{uuid.uuid4().hex[:16]}"
    with conn:
        db.insert_assessment(
            conn,
            assessment_id,
            alert_id,
            req.verdict,
            typology=req.typology,
            rationale=req.rationale,
            model="manual",
        )
    return {"assessment_id": assessment_id}


@app.get("/api/alerts/{alert_id}")
def alert_detail(alert_id: str, request: Request):
    conn = _data_conn(request)
    alert = db.get_alert(conn, alert_id)
    if not alert:
        raise HTTPException(404, "alert not found")
    return {
        "alert": {k: v for k, v in alert.items() if k != "movements"},
        "movements": alert["movements"],
        "accounts": db.alert_accounts(conn, alert_id),
        "assessments": db.get_assessments(conn, alert_id),
        "notes": db.list_notes(conn, alert_id),
    }


class NoteRequest(BaseModel):
    body: str
    author: str | None = None


@app.post("/api/alerts/{alert_id}/notes", status_code=201)
def add_note(alert_id: str, req: NoteRequest, request: Request):
    conn = _data_conn(request)
    if not db.get_alert(conn, alert_id):
        raise HTTPException(404, "alert not found")
    note_id = f"n_{uuid.uuid4().hex[:16]}"
    with conn:
        db.insert_note(conn, note_id, alert_id, req.author, req.body)
    return {"note_id": note_id}


@app.get("/api/eval")
def eval_report():
    report = db.DB_PATH.parent / "eval_report.json"
    if not report.exists():
        raise HTTPException(404, "no eval report — run python -m app.evaluate")
    return json.loads(report.read_text())


@app.post("/api/chat")
def chat(req: ChatRequest, request: Request):
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        raise HTTPException(503, "OPENAI_API_KEY not configured")
    uid = _uid(request)

    def stream():
        q: queue.Queue = queue.Queue()

        def producer():
            try:
                conn = db.ensure_db(user_id=uid)
                for ev in run_agent(
                    req.messages, conn, alert_id=req.alert_id, sar=req.sar, api_key=api_key
                ):
                    q.put(ev)
            except Exception as e:  # noqa: BLE001 - surface to client
                q.put({"type": "error", "text": str(e)})
            finally:
                q.put(None)

        threading.Thread(target=producer, daemon=True).start()
        while True:
            item = q.get()
            if item is None:
                break
            yield f"data: {json.dumps(item, default=str)}\n\n"
        yield "data: {\"type\": \"done\"}\n\n"

    async def async_stream():
        # Bridge the blocking sync generator off the event loop.
        loop = asyncio.get_event_loop()
        gen = stream()

        def _next():
            try:
                return next(gen)
            except StopIteration:
                return None

        while True:
            chunk = await loop.run_in_executor(None, _next)
            if chunk is None:
                break
            yield chunk

    return StreamingResponse(async_stream(), media_type="text/event-stream")


@app.get("/api/ego")
def ego(request: Request, account: str, depth: int = 2, direction: str = "both",
        since: str | None = None, until: str | None = None):
    """Aggregated ego-subgraph around an account (see db.ego_network)."""
    if not account:
        raise HTTPException(400, "account is required")
    conn = _data_conn(request)
    result = db.ego_network(conn, account, depth=depth, direction=direction,
                            since=since, until=until)
    if not result["nodes"]:
        raise HTTPException(404, f"no movements for account {account}")
    return result


# --- investigations (persistent, agent-driven) ---

class InvestigationRequest(BaseModel):
    subject: str | None = None
    account_ids: list[str] | None = None
    alert_id: str | None = None
    title: str | None = None


def _owns(inv_or_sched: dict | None, uid: str | None) -> bool:
    """Ownership check for per-user rows; shared rows (user_id NULL — e.g.
    Slack-triggered work) stay reachable by everyone."""
    return inv_or_sched is not None and inv_or_sched.get("user_id") in (None, uid)


@app.get("/api/investigations")
def investigations(request: Request, status: str | None = None):
    conn = appdb.ensure_app_db()
    try:
        return appdb.list_investigations(conn, status=status, user_id=_uid(request))
    finally:
        conn.close()


@app.post("/api/investigations", status_code=201)
def create_investigation(req: InvestigationRequest, request: Request):
    if not (req.subject or req.account_ids or req.alert_id):
        raise HTTPException(400, "subject, account_ids or alert_id is required")
    uid = _uid(request)
    requester = {"user": (getattr(request.state, "user", None) or {}).get("name") or "console"}
    inv_id = mentions.start_investigation(
        subject=req.subject, account_ids=req.account_ids,
        alert_id=req.alert_id, title=req.title, source="manual",
        requester=requester, user_id=uid,
    )
    return {"investigation_id": inv_id}


@app.get("/api/investigations/{inv_id}")
def investigation_detail(inv_id: str, request: Request):
    conn = appdb.ensure_app_db()
    try:
        inv = appdb.get_investigation(conn, inv_id)
        if not _owns(inv, _uid(request)):
            raise HTTPException(404, "investigation not found")
        return {
            "investigation": inv,
            "accounts": appdb.investigation_accounts(conn, inv_id),
            "hypotheses": appdb.list_hypotheses(conn, inv_id),
            "steps": appdb.list_steps(conn, inv_id),
            "reports": appdb.list_reports(conn, inv_id),
            "deliveries": appdb.list_deliveries(conn, inv_id=inv_id),
        }
    finally:
        conn.close()


@app.post("/api/investigations/{inv_id}/run")
def rerun_investigation(inv_id: str, request: Request):
    conn = appdb.ensure_app_db()
    inv = appdb.get_investigation(conn, inv_id)
    if not _owns(inv, _uid(request)):
        conn.close()
        raise HTTPException(404, "investigation not found")
    if inv["status"] == "running":
        conn.close()
        raise HTTPException(409, "investigation is already running")
    appdb.update_investigation(conn, inv_id, status="queued",
                               verdict=None, summary=None, error=None)
    conn.commit()
    conn.close()
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        raise HTTPException(503, "OPENAI_API_KEY not configured")
    investigate.run_in_background(inv_id, api_key=api_key)
    return {"ok": True}


# --- schedules (recurring investigations) ---

@app.get("/api/schedules")
def schedules(request: Request):
    conn = appdb.ensure_app_db()
    try:
        return appdb.list_schedules(conn, user_id=_uid(request))
    finally:
        conn.close()


@app.post("/api/schedules/{sched_id}/cancel")
def cancel_schedule(sched_id: str, request: Request):
    conn = appdb.ensure_app_db()
    sched = appdb.get_schedule(conn, sched_id)
    if not _owns(sched, _uid(request)):
        conn.close()
        raise HTTPException(404, "schedule not found")
    appdb.update_schedule(conn, sched_id, enabled=0)
    conn.commit()
    conn.close()
    return {"ok": True}


@app.post("/api/schedules/{sched_id}/run")
def run_schedule_now(sched_id: str, request: Request):
    conn = appdb.ensure_app_db()
    sched = appdb.get_schedule(conn, sched_id)
    if not _owns(sched, _uid(request)):
        conn.close()
        raise HTTPException(404, "schedule not found")
    if not sched["enabled"]:
        conn.close()
        raise HTTPException(409, "schedule is cancelled")
    appdb.update_schedule(
        conn, sched_id,
        next_run_at=mentions._iso(datetime.now(timezone.utc)))
    conn.commit()
    conn.close()
    return {"ok": True, "launched": scheduler.run_due()}


# --- datasets ---

@app.get("/api/datasets")
def api_datasets(request: Request):
    return {"datasets": datasets.list_datasets(user_id=_uid(request))}


@app.post("/api/datasets/import", status_code=201)
async def api_import_dataset(
    request: Request,
    name: str = Form(...),
    movements: UploadFile = File(...),
):
    try:
        return datasets.import_dataset(name, await movements.read(), user_id=_uid(request))
    except ValueError as e:
        raise HTTPException(422, {"errors": e.args[0] if e.args else str(e)})
    except Exception as e:  # noqa: BLE001 — surface import failures, not a 500
        raise HTTPException(422, {"errors": [str(e)]})


class SqlImportRequest(BaseModel):
    name: str
    dsn: str
    query: str  # movements contract query; enrichment columns optional


@app.post("/api/datasets/import-sql", status_code=201)
def api_import_sql_dataset(req: SqlImportRequest, request: Request):
    try:
        return datasets.import_sql_dataset(req.name, req.dsn, req.query,
                                           user_id=_uid(request))
    except ValueError as e:
        raise HTTPException(422, {"errors": e.args[0] if e.args else str(e)})


class TestConnectionRequest(BaseModel):
    dsn: str


@app.post("/api/datasets/test-connection")
def api_test_connection(req: TestConnectionRequest):
    try:
        return datasets.test_connection(req.dsn)
    except ValueError as e:
        raise HTTPException(422, {"errors": e.args[0] if e.args else str(e)})
    except Exception as e:  # noqa: BLE001 — driver errors surfaced verbatim
        raise HTTPException(422, {"errors": [str(e)]})


@app.post("/api/datasets/{name}/refresh")
def api_refresh_dataset(name: str, request: Request):
    try:
        return datasets.refresh_dataset(name, user_id=_uid(request))
    except KeyError:
        raise HTTPException(404, "dataset not found")
    except ValueError as e:
        raise HTTPException(422, {"errors": e.args[0] if e.args else str(e)})


@app.post("/api/datasets/{name}/activate")
def api_activate_dataset(name: str, request: Request):
    try:
        return datasets.activate_dataset(name, user_id=_uid(request))
    except KeyError:
        raise HTTPException(404, "dataset not found")
    except ValueError as e:
        raise HTTPException(422, {"errors": e.args[0] if e.args else str(e)})


@app.delete("/api/datasets/{name}")
def api_delete_dataset(name: str, request: Request):
    try:
        return datasets.delete_dataset(name, user_id=_uid(request))
    except KeyError:
        raise HTTPException(404, "dataset not found")
    except ValueError as e:
        raise HTTPException(422, {"errors": e.args[0] if e.args else str(e)})


# --- reports + delivery ---

def _report_owned(conn, report: dict | None, uid: str | None) -> bool:
    if not report:
        return False
    inv = appdb.get_investigation(conn, report["investigation_id"])
    return _owns(inv, uid)


@app.get("/api/reports/{report_id}")
def get_report(report_id: str, request: Request):
    conn = appdb.ensure_app_db()
    try:
        report = appdb.get_report(conn, report_id)
        if not _report_owned(conn, report, _uid(request)):
            raise HTTPException(404, "report not found")
        return {
            "report": report,
            "deliveries": appdb.list_deliveries(conn, report_id=report_id),
        }
    finally:
        conn.close()


class DeliverRequest(BaseModel):
    channel: str  # slack | resend | simulated
    target: str | None = None


@app.post("/api/reports/{report_id}/deliver")
def deliver(report_id: str, req: DeliverRequest, request: Request):
    conn = appdb.ensure_app_db()
    try:
        report = appdb.get_report(conn, report_id)
        if not _report_owned(conn, report, _uid(request)):
            raise HTTPException(404, "report not found")
        result = notify.deliver_report(conn, report, req.channel, target=req.target)
        if result.get("status") == "failed":
            raise HTTPException(502, result.get("error") or "delivery failed")
        return result
    finally:
        conn.close()


@app.get("/api/deliveries")
def deliveries(limit: int = 50):
    conn = appdb.ensure_app_db()
    try:
        return appdb.list_deliveries(conn, limit=limit)
    finally:
        conn.close()


# --- integration settings ---

@app.get("/api/settings/integrations")
def get_integrations(request: Request):
    conn = appdb.ensure_app_db()
    try:
        settings = appdb.all_settings(conn)
        base = oauth.resolve_base_url(request, settings)
        installs = appdb.list_slack_installations(conn)
        for inst in installs:
            inst.pop("bot_token", None)  # never expose tokens to the API
        return {
            "settings": integ.public_view(settings),
            "slack_installations": installs,
            "runtime": {**socket_mode.status(), **scheduler.status()},
            "urls": {
                "base": base,
                "slack_hook": f"{base}/api/hooks/slack",
                "slack_manifest": f"{base}/api/slack/manifest.json",
            },
        }
    finally:
        conn.close()


@app.put("/api/settings/integrations")
def update_integrations(updates: dict[str, str]):
    conn = appdb.ensure_app_db()
    try:
        written = integ.apply_updates(conn, updates)
        conn.commit()
        socket_mode.ensure_running()  # pick up token changes without restart
        return {
            "updated": written,
            "settings": integ.public_view(appdb.all_settings(conn)),
            "runtime": {**socket_mode.status(), **scheduler.status()},
        }
    finally:
        conn.close()


class TestRequest(BaseModel):
    channel: str
    team_id: str | None = None  # test a specific workspace install
    target: str | None = None   # channel override


@app.post("/api/settings/test")
def test_integration(req: TestRequest):
    conn = appdb.ensure_app_db()
    try:
        return notify.test_channel(
            conn, req.channel, team_id=req.team_id, target=req.target)
    finally:
        conn.close()


# --- "Add to Slack" OAuth (app created from GET /api/slack/manifest.json) ---

@app.get("/api/slack/manifest.json")
def slack_manifest(request: Request):
    """Ready-made Slack app manifest — paste it at api.slack.com ->
    'Create New App -> From a manifest' to get client_id/secret."""
    conn = appdb.ensure_app_db()
    try:
        base = oauth.resolve_base_url(request, appdb.all_settings(conn))
        return oauth.slack_manifest(base)
    finally:
        conn.close()


def _settings_redirect(**params) -> RedirectResponse:
    return _spa_redirect("/settings", **params)


@app.get("/api/oauth/slack/start")
def slack_oauth_start(request: Request, next: str | None = None):
    """Redirect to Slack's consent screen (the 'Add to Slack' button target).
    `next` is a local SPA path the callback redirects back to (settings by
    default; onboarding passes /onboarding). Any number of workspaces can
    install — each lands as a row in slack_installations."""
    conn = appdb.ensure_app_db()
    try:
        settings = appdb.all_settings(conn)
        if not settings.get("slack_client_id"):
            raise HTTPException(
                400,
                "slack_client_id não configurado — crie o app em api.slack.com "
                "a partir de /api/slack/manifest.json e informe client_id/secret",
            )
        base = oauth.resolve_base_url(request, settings)
        url, state = oauth.slack_authorize_url(settings["slack_client_id"], base)
        user = appdb.get_session_user(conn, auth.session_token(request))
        appdb.create_oauth_state(conn, "slack", state=state, payload={
            "next": (next if next and next.startswith("/")
                     and not next.startswith("//") else ""),
            "installer_user_id": (user or {}).get("user_id"),
        })
        conn.commit()
        return RedirectResponse(url)
    finally:
        conn.close()


@app.get("/api/oauth/slack/callback")
def slack_oauth_callback(request: Request, code: str | None = None,
                       state: str = "", error: str | None = None):
    conn = appdb.ensure_app_db()
    try:
        settings = appdb.all_settings(conn)
        saved = appdb.pop_oauth_state(conn, "slack", state or "") if state else None
        payload = (saved or {}).get("payload") or {}
        target = payload.get("next") or "/settings"
        if not target.startswith("/") or target.startswith("//"):
            target = "/settings"
        if error:
            conn.commit()
            return _spa_redirect(target, error=f"slack: {error}")
        if not code or saved is None:
            conn.commit()
            return _spa_redirect(target, error="slack: estado inválido — tente de novo")
        base = oauth.resolve_base_url(request, settings)
        data = oauth.slack_exchange_code(settings, code, base)
        if not data.get("ok"):
            conn.commit()
            return _spa_redirect(target, error=f"slack: {data.get('error', 'oauth_failed')}")
        team = data.get("team") or {}
        webhook = data.get("incoming_webhook") or {}
        if team.get("id"):
            appdb.upsert_slack_installation(
                conn, team["id"], team.get("name"),
                bot_token=data.get("access_token", ""),
                bot_user_id=data.get("bot_user_id"),
                default_channel=webhook.get("channel_id"),
                installer_user_id=payload.get("installer_user_id"))
            appdb.set_setting(conn, "slack_enabled", "1")
        else:
            # no team id — keep the legacy single-workspace settings path
            updates = {
                "slack_enabled": "1",
                "slack_bot_token": data.get("access_token", ""),
                "slack_team_id": "",
                "slack_team_name": "",
            }
            if webhook.get("channel_id"):
                updates["slack_channel"] = webhook["channel_id"]
            integ.apply_updates(conn, updates)
        conn.commit()
    finally:
        conn.close()
    socket_mode.ensure_running()  # pick up the fresh bot/app tokens
    return _spa_redirect(target, installed="slack")


class DisconnectRequest(BaseModel):
    team_id: str | None = None  # uninstall one workspace; empty clears manual config


@app.post("/api/settings/{channel}/disconnect")
def disconnect_integration(channel: str, req: DisconnectRequest | None = None):
    """Remove a workspace install (by team_id), or clear the manual Slack
    credentials when no team_id is given. App-level keys are kept."""
    if channel != "slack":
        raise HTTPException(400, "channel must be slack")
    conn = appdb.ensure_app_db()
    try:
        if req and req.team_id:
            appdb.delete_slack_installation(conn, req.team_id)
        else:
            integ.apply_updates(conn, {
                "slack_bot_token": "", "slack_team_id": "",
                "slack_team_name": "", "slack_enabled": "0",
            })
        conn.commit()
    finally:
        conn.close()
    socket_mode.ensure_running()
    return {"ok": True}


# --- inbound hooks (slack) + local simulator ---

def _handle_slack_event(event: dict, team_id: str | None = None):
    """Process a Slack app_mention in the background and post the ack."""
    conn = appdb.ensure_app_db()
    settings = appdb.all_settings(conn)
    conn.close()
    try:
        result = mentions.handle_mention(
            "slack", event.get("text") or "",
            requester={
                "user": event.get("user"),
                "channel": event.get("channel"),
                "deliver_to": {"kind": "slack", "channel": event.get("channel"),
                               "team_id": team_id},
            },
        )
        notify.slack_post_message(settings, result["reply"],
                                  channel=event.get("channel"), team_id=team_id)
    except Exception as e:  # noqa: BLE001 - ack the failure instead of hanging
        notify.slack_post_message(
            settings, f"⚠️ Varda falhou ao iniciar a investigação: {e}",
            channel=event.get("channel"), team_id=team_id)


@app.post("/api/hooks/slack")
async def slack_hook(request: Request):
    """Slack Events API endpoint: URL verification + app_mention events.
    Configure as the app's Event Subscription Request URL (needs a public URL,
    e.g. a tunnel to :8000) — or use Socket Mode instead."""
    body = await request.body()
    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        raise HTTPException(400, "invalid JSON")

    if payload.get("type") == "url_verification":
        return {"challenge": payload.get("challenge")}

    conn = appdb.ensure_app_db()
    settings = appdb.all_settings(conn)
    conn.close()
    secret = settings.get("slack_signing_secret", "")
    if secret:
        ts = request.headers.get("x-slack-request-timestamp", "")
        sig = request.headers.get("x-slack-signature", "")
        if not notify.verify_slack_signature(secret, ts, body, sig):
            raise HTTPException(401, "invalid slack signature")

    # Slack retries slow/un-acked deliveries — don't process duplicates
    if request.headers.get("x-slack-retry-num"):
        return {"ok": True}

    event = payload.get("event") or {}
    is_mention = event.get("type") == "app_mention"
    is_dm = (event.get("type") == "message" and event.get("channel_type") == "im"
             and not event.get("bot_id"))
    if payload.get("type") == "event_callback" and (is_mention or is_dm):
        threading.Thread(
            target=_handle_slack_event,
            args=(event, payload.get("team_id")), daemon=True).start()
    return {"ok": True}


class SimulateRequest(BaseModel):
    text: str
    channel: str = "slack"  # slack | simulated
    user: str | None = None


@app.post("/api/simulate/mention", status_code=201)
def simulate_mention(req: SimulateRequest, request: Request):
    """Local simulation of an inbound @Varda mention — runs the exact same
    pipeline as a real Slack mention without any credentials."""
    source = req.channel if req.channel == "slack" else "simulated"
    user = getattr(request.state, "user", None)
    result = mentions.handle_mention(
        source, f"@Varda {req.text}",
        requester={"user": req.user or (user or {}).get("name") or "console-sim",
                   "channel": "#simulado", "deliver_to": {}},
        user_id=_uid(request))
    return result


# --- static frontend ---
# Registered last so /api/* routes always win. Lets the container serve the
# console and the API on a single port (vite dev server is only for local dev).
DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"
if DIST.exists():

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str):
        candidate = (DIST / full_path).resolve()
        if full_path.startswith("api/") or not candidate.is_relative_to(DIST):
            raise HTTPException(404)
        if candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(DIST / "index.html")
