#!/usr/bin/env bash
# One-command demo: ingest -> detect -> evaluate -> streamlit.
# Usage: ./run_demo.sh [--triage] [extra streamlit args]
set -euo pipefail
cd "$(dirname "$0")"

PY=".venv/bin/python"
[ -x "$PY" ] || PY="python3"

TRIAGE=0
if [ "${1:-}" = "--triage" ]; then
  TRIAGE=1
  shift
fi

"$PY" -m app.ingest
"$PY" -m app.detect
"$PY" -m app.evaluate

if [ "$TRIAGE" = "1" ]; then
  # requires #13 (batch triage) + OPENAI_API_KEY
  "$PY" -m app.triage || echo "warn: triage skipped (module not present or failed)"
fi

if [ -z "${OPENAI_API_KEY:-}" ]; then
  echo "warn: OPENAI_API_KEY not set — LLM features will be unavailable"
fi

ENTRY="app/Home.py"
if [ ! -f "$ENTRY" ]; then
  echo "note: $ENTRY not present yet (Track B #6) — pipeline done, dashboard not launched"
  exit 0
fi
exec streamlit run "$ENTRY" "$@"
