#!/usr/bin/env bash
# Start the API server (FastAPI + SQLite) on port 8000 in the background.
# Log: .run/server.log   Process id: .run/server.pid
set -euo pipefail
root="$(cd "$(dirname "$0")" && pwd)"
run_dir="$root/.run"
mkdir -p "$run_dir"

if lsof -nP -iTCP:8000 -sTCP:LISTEN >/dev/null 2>&1; then
  echo "Port 8000 is already in use; the API server may already be running." >&2
  exit 1
fi

cd "$root/app/server"
nohup .venv/bin/uvicorn collector_server.main:app --port 8000 --reload \
  > "$run_dir/server.log" 2>&1 &
echo $! > "$run_dir/server.pid"
echo "API server started in the background (pid $!). Log: $run_dir/server.log"
