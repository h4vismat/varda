# varda

varda is a local anti-money-laundering (AML) demo. It loads the bundled parties, accounts, and money movements into SQLite, runs rule-based detectors for patterns such as circular flows and rapid pass-throughs, and compares the alerts against labeled cases.

## Getting started

Access [Varda-AML](varda-aml.fly.dev) for a live version.

You need [Git](https://git-scm.com/), Bash, and Python 3.10 or newer. The command-line pipeline (ingest/detect/evaluate) uses only the standard library; the dashboard and LLM features need `requirements.txt` installed:

```sh
git clone https://github.com/h4vismat/varda.git
cd varda
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

For LLM investigation features, put `OPENAI_API_KEY` in `.env` at the repo root (see `.env.example`) or export it. For the React console (`--react`), you also need Node.js.

## Agentic features

Beyond alert triage, Varda runs **persistent investigations**: the agent proposes
hypotheses about accounts and money movements (mule accounts, smurfing, layering
chains, plus benign lookalikes like payroll/retail), tests them against the data,
marks each supported or refuted, and finishes with a verdict and a markdown report.
Every step is stored in `data/varda_app.db` — a separate database from `varda.db`,
so re-ingesting the dataset never wipes investigations, reports, or integration
credentials.

- **React console**: `/investigations` lists and starts investigations;
  `/investigations/<id>` shows hypotheses, the step timeline, the report, and
  deliveries. `/settings` configures the integrations.
- **API**: `POST /api/investigations` `{subject?, account_ids?, alert_id?}` starts
  one in the background; `GET /api/investigations/<id>` returns status, hypotheses,
  steps and reports; `POST /api/reports/<id>/deliver` sends a report to
  `slack|resend|simulated`.

### Sign-in & onboarding (per-user workspaces)

The console supports OAuth sign-in — **Google** and **GitHub** — with a session
cookie (`varda_session`, 30 days, httponly). Auth turns on automatically when a
provider is configured: set `GOOGLE_CLIENT_ID`/`GOOGLE_CLIENT_SECRET` and/or
`GITHUB_CLIENT_ID`/`GITHUB_CLIENT_SECRET` in `.env` (seeded into Settings on
startup) with authorized redirect URIs `<BASE_URL>/api/auth/{provider}/callback`.
`AUTH_REQUIRED=1` forces sign-in even without providers; `DEV_LOGIN=1` (implicit
on localhost) adds a *continue without sign-in* bypass on the login page. With
no provider and no `AUTH_REQUIRED`, the app stays open as before.

After the first sign-in the user lands on **onboarding**: pick the bundled
synthetic **sandbox** or connect a **SQL data source** (the same movements-query
contract as the Datasets page). The choice is stored on the user
(`users.dataset` in `varda_app.db`) — each signed-in user gets an isolated
workspace: their own datasets (`datasets.user_id`), investigations and
schedules. Agents, detectors, the explorer and every investigation (pinned at
creation) run queries against the user's chosen source; the shared `synthetic`
dataset stays available to everyone. Switching a user's dataset disables only
their schedules.

### Recurring investigations (schedules)

Mentions can also schedule periodic monitoring — a background scheduler in the
API process polls due schedules every ~15s and fires a fresh investigation each
interval, delivering each report to the requested channel:

```
@Varda investigue as contas a_…, a_… a cada 24 horas e mande o relatório via e-mail
@Varda investigate accounts a_… each 30 minutes via slack
@Varda pare de investigar a_…          # cancels the matching schedule
```

Mention text is parsed by the LLM (`gpt-4o-mini`, structured JSON output), so
free-form phrasing works — "twice a day", "check every weekday", typos, other
languages. The regex parser remains as the fallback when `OPENAI_API_KEY` is
missing or the call fails. Either way the result is validated before use:
entity ids must match the id format *and* appear verbatim in the message,
intervals are clamped (min 60s), channels are whitelisted, and ids that don't
exist in the dataset are dropped and called out in the reply.

Intervals: "a cada N minutos/horas/dias/semanas", "every N hours", or keywords
("diariamente", "daily", "hourly", "weekly"). The first run fires immediately.
Channel override: "via resend|slack|simulado" (or "via e-mail/gmail" —
same mailer) — resend resolves the recipient from an explicit address in the
text, the requester's Slack profile e-mail, or the `resend_to` setting.
Schedules live in the `schedules` table and
are listed/managed at `/investigations` (run now / cancel) and via
`GET /api/schedules`, `POST /api/schedules/<id>/{run,cancel}`.

### Slack / Resend

Stored in `varda_app.db` (secrets masked in the API); app-level credentials
come from `.env`/fly secrets — Slack is the exception, manageable in Settings:

- **Slack** — either Socket Mode (`slack_app_token`, works from localhost, no
  public URL needed; listener starts automatically when enabled) or the HTTP
  Events endpoint `POST /api/hooks/slack` (URL verification + `app_mention`,
  signature-checked with `slack_signing_secret`). Replies/reports go through
  `chat.postMessage` with the installing workspace's bot token.

  **Add to Slack** — any user installs Varda into their own workspace with the
  button in Settings (also offered during onboarding). Create the Slack app
  once at api.slack.com → "From a manifest" using the ready-made
  `GET /api/slack/manifest.json`, set `SLACK_CLIENT_ID`/`SLACK_CLIENT_SECRET`
  in `.env`/fly secrets (app credentials are env-only, never editable in the
  UI — same for `SLACK_APP_TOKEN`/`SLACK_SIGNING_SECRET`), then each workspace
  install via the OAuth v2 flow (`/api/oauth/slack/start` → `…/callback`)
  lands as a row in
  `slack_installations` — bot token, team name and default channel per
  workspace, so multiple workspaces can be connected at once. Events are
  routed by `team_id`, replies and reports use that workspace's token, and
  each install can be tested/disconnected individually in Settings. The OAuth
  redirect goes through the browser, so the flow works on localhost too. The
  manual `slack_bot_token`/`slack_channel` settings remain as a
  single-workspace fallback.
- **Resend** — reports sent via the Resend e-mail API. Set `RESEND_API_KEY`
  (plus optional `RESEND_FROM`/`RESEND_TO`) in `.env`/fly secrets. The default
  sender is `Varda <investigacoes@varda.vilverin.com>` — a verified domain is
  required for delivery; `onboarding@resend.dev` also works for testing but
  only delivers to your own Resend account address. "via e-mail/gmail/resend"
  in a mention all route here — it's the only mailer.

Mentioning `@Varda investigue a conta a_…` on Slack creates an
investigation, acknowledges immediately, and posts the report back to the
originating channel when it completes (`auto_deliver`). Use the **Simular menção**
box in Settings (or `POST /api/simulate/mention`) to run the exact same pipeline
locally without any credentials; deliveries then land in the simulated log shown
in Settings → Entregas recentes.

## Datasets — CSV import

The app works on whichever dataset is **active**. Upload a single CSV at
`/datasets` (or `POST /api/datasets/import`, multipart field `movements`); the
importer validates the contract, derives the rest, builds a queryable SQLite
DB, and runs the pattern detectors so alerts are generated automatically.

Contract — one file, `movements.csv` (extra columns are ignored):

| columns |
|---|
| `movement_id, source_account_id, destination_account_id, amount_minor, currency, settled_at` |

That's the whole required surface — every endpoint gets a synthesized account
and party. `amount_minor` must be a positive integer and `settled_at` ISO 8601.
Validation errors are reported per row.

Optional **enrichment columns** on the same rows are folded into real
accounts/parties instead of synthesized ones: `source_party_id` /
`destination_party_id`, `source_account_type` / `destination_account_type`,
`source_party_tax_number_type`, `source_party_tax_number`, and
`destination_party_tax_number_type`, `destination_party_tax_number`. A
denormalized transactions export joined with customer data fulfills the whole
contract in one file.

`GET /api/datasets` lists registered datasets; `POST /api/datasets/<name>/activate`
switches (recurring schedules are disabled on switch — their entity ids belong
to the old base); `DELETE /api/datasets/<name>` removes an inactive one.
Datasets live under `data/datasets/<name>/` (source CSVs + built `varda.db`).

### SQL sources

Instead of a file, a dataset can come from a live query — `postgres://`,
`mysql://`/`mariadb://`, or `sqlite:///path.db` DSNs (`psycopg` + `pymysql`,
both lazy-imported). `POST /api/datasets/import-sql` accepts
`{name, dsn, query}`; the query must return the movements columns (rename
with `AS`) and may include the same enrichment columns — one denormalized
query fulfills the whole contract.

The query and DSN are stored with the dataset (the DSN is masked in API
responses), so `POST /api/datasets/<name>/refresh` re-runs it and rebuilds
in place — new source rows become new accounts/movements/alerts without
re-importing. `POST /api/datasets/test-connection` validates a DSN before
import. Result sets are capped at 500k rows — refine large queries with
WHERE/LIMIT.

## Deploy (Fly.io)

The repo ships a single-container deploy: the vite-built console is served by
FastAPI on the same port, `varda.db` is baked into the image, and
`varda_app.db` (investigations, schedules, integration secrets) persists on a
mounted volume.

```sh
flyctl apps create varda-aml
flyctl volumes create varda_data --region gru --size 1 -a varda-aml
flyctl secrets set OPENAI_API_KEY=... -a varda-aml
flyctl deploy -a varda-aml
```

Then open the app, go to Settings, and paste the integration tokens — the
Socket Mode listener and the scheduler start inside the container
(`min_machines_running = 1` keeps it always-on). Dataset updates need
`flyctl deploy` again (or re-ingest + `fly ssh sftp` the new `varda.db`).

## Run the demo

From the repository root:

```sh
./run_demo.sh
```

The script uses `.venv/bin/python` if it exists and is executable, otherwise it uses `python3` from your `PATH`. It runs three steps:

1. **Ingest:** Load `datasets/data/` into `data/varda.db`. This replaces any existing database at that path, including local alerts, assessments, and notes.
2. **Detect:** Store alerts and their supporting movements in the database.
3. **Evaluate:** Compare alerts with `datasets/evaluation/` and write `data/eval_report.json`. The terminal summary includes planted cases detected and benign controls flagged.

It then launches the Streamlit dashboard (`app/Home.py`). Flags:

- `--triage` — run the LLM batch triage over the alert queue first (needs `OPENAI_API_KEY`; verdicts persist in the database)
- `--react` — also start the FastAPI backend on :8000 and the React console (vite dev) on :5173 alongside Streamlit

## Contributing

1. Create a branch from an up-to-date `main` and make your change there.
2. Run the demo as a smoke check. There is no separate test suite, lint command, or pre-commit hook configured in this checkout. If you change a detector, review the evaluation summary and note any changes in the results.
3. Commit your changes without generated files from `data/` or local configuration from `.env`. Update this README if you change how to set up or run the project.
4. Push your branch and open a pull request against `main` with a summary and what you verified.
