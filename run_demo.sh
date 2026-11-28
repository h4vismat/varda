#!/usr/bin/env bash
# One-command demo: ingest -> detect -> evaluate -> streamlit.
# Usage: ./run_demo.sh [--triage] [--react] [extra streamlit args]
#   --triage  run the LLM batch triage over the alert queue first (#13)
#   --react   also start the FastAPI backend (:8000) and the React console
#             (vite dev :5173) alongside Streamlit (:8501)
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$PWD"

PY=".venv/bin/python"
[ -x "$PY" ] || PY="python3"

TRIAGE=0
REACT=0
while [ $# -gt 0 ]; do
  case "$1" in
    --triage) TRIAGE=1; shift ;;
    --react)  REACT=1; shift ;;
    *) break ;;
  esac
done

"$PY" -m app.ingest
"$PY" -m app.detect
"$PY" -m app.evaluate

if [ "$TRIAGE" = "1" ]; then
  "$PY" -m app.triage || echo "warn: triage skipped (module not present or failed)"
fi

if [ -z "${OPENAI_API_KEY:-}" ] && ! grep -q 'OPENAI_API_KEY=.\+' .env 2>/dev/null; then
  echo "warn: OPENAI_API_KEY not set — LLM features will be unavailable"
fi

PIDS=()
cleanup() { kill "${PIDS[@]}" 2>/dev/null || true; }
trap cleanup EXIT INT TERM

if [ "$REACT" = "1" ]; then
  if [ ! -d frontend/node_modules ]; then
    echo "installing frontend deps (first run)..."
    (cd frontend && npm install)
  fi
  (cd app && "$ROOT/$PY" -m uvicorn api:app --port 8000) & PIDS+=($!)
  (cd frontend && npm run dev) & PIDS+=($!)
  echo "API:    http://localhost:8000"
  echo "React:  http://localhost:5173"
fi

ENTRY="app/Home.py"
if [ -f "$ENTRY" ]; then
  echo "Streamlit: http://localhost:8501"
  # headless skips the interactive first-run email prompt
  "$ROOT/.venv/bin/streamlit" run "$ENTRY" --server.headless true "$@"
elif [ "$REACT" = "1" ]; then
  echo "note: $ENTRY not present — running backend + React only (Ctrl-C to stop)"
  wait
else
  echo "note: $ENTRY not present — pipeline done, nothing to launch"
fi
