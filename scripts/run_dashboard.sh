#!/usr/bin/env bash
# Start the dashboard with the built-in emulator (macOS / Linux). Plug and play:
# creates .venv and installs requirements on first run.
# Usage:  bash scripts/run_dashboard.sh [port]
set -euo pipefail
cd "$(dirname "$0")/.."
PORT="${1:-8000}"

PY=""
for cand in python3 python; do
  if command -v "$cand" >/dev/null 2>&1 && "$cand" -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"; then
    PY="$cand"; break
  fi
done
[ -n "$PY" ] || { echo "Python 3.10 or newer is needed (https://www.python.org/downloads/)." >&2; exit 1; }

if [ ! -x .venv/bin/python ]; then
  echo "First run: creating .venv and installing requirements (about a minute)..."
  "$PY" -m venv .venv
fi
if ! .venv/bin/python -c "import fastapi, uvicorn, networkx" 2>/dev/null; then
  .venv/bin/python -m pip install -q --disable-pip-version-check -r requirements.txt
fi

echo
echo "Dashboard: http://localhost:$PORT   (press Ctrl+C to stop)"
( sleep 2; (command -v open >/dev/null && open "http://localhost:$PORT") || (command -v xdg-open >/dev/null && xdg-open "http://localhost:$PORT") || true ) >/dev/null 2>&1 &
exec .venv/bin/python -m uvicorn dashboard.server:app --port "$PORT"
