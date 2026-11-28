# varda

varda is a local anti-money-laundering (AML) demo. It loads the bundled parties, accounts, and money movements into SQLite, runs rule-based detectors for patterns such as circular flows and rapid pass-throughs, and compares the alerts against labeled cases.

## Getting started

You need [Git](https://git-scm.com/), Bash, and Python 3.10 or newer. The command-line pipeline (ingest/detect/evaluate) uses only the standard library; the dashboard and LLM features need `requirements.txt` installed:

```sh
git clone https://github.com/h4vismat/varda.git
cd varda
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

For LLM investigation features, put `OPENAI_API_KEY` in `.env` at the repo root (see `.env.example`) or export it. For the React console (`--react`), you also need Node.js.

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
