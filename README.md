# varda

varda is a local anti-money-laundering (AML) demo. It loads the bundled parties, accounts, and money movements into SQLite, runs rule-based detectors for patterns such as circular flows and rapid pass-throughs, and compares the alerts against labeled cases.

## Getting started

You need [Git](https://git-scm.com/), Bash, and Python 3.10 or newer with the standard-library `sqlite3` module. The command-line pipeline uses only the Python standard library: you do not need to install `requirements.txt`, start a database server, or create a `.env` file. No `OPENAI_API_KEY` is needed.

```sh
git clone https://github.com/h4vismat/varda.git
cd varda
```

## Run the demo

From the repository root:

```sh
./run_demo.sh
```

The script uses `.venv/bin/python` if it exists and is executable, otherwise it uses `python3` from your `PATH`. It runs three steps:

1. **Ingest:** Load `datasets/data/` into `data/varda.db`. This replaces any existing database at that path, including local alerts, assessments, and notes.
2. **Detect:** Store alerts and their supporting movements in the database.
3. **Evaluate:** Compare alerts with `datasets/evaluation/` and write `data/eval_report.json`. The terminal summary includes planted cases detected and benign controls flagged.

This checkout does not include the dashboard or LLM triage module. A warning about a missing API key and a note that the dashboard did not launch are expected on a fresh checkout.

## Contributing

1. Create a branch from an up-to-date `main` and make your change there.
2. Run the demo as a smoke check. There is no separate test suite, lint command, or pre-commit hook configured in this checkout. If you change a detector, review the evaluation summary and note any changes in the results.
3. Commit your changes without generated files from `data/` or local configuration from `.env`. Update this README if you change how to set up or run the project.
4. Push your branch and open a pull request against `main` with a summary and what you verified.
