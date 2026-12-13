#!/usr/bin/env bash
# Start the web app (Vite dev server, port 5173) in the background.
# It proxies /api to port 8000, so start_server.sh must be running too.
# Log: .run/app.log   Process id: .run/app.pid
set -euo pipefail
root="$(cd "$(dirname "$0")" && pwd)"
run_dir="$root/.run"
mkdir -p "$run_dir"

if lsof -nP -iTCP:5173 -sTCP:LISTEN >/dev/null 2>&1; then
  echo "Port 5173 is already in use; the web app may already be running." >&2
  exit 1
fi

cd "$root/app/web"
nohup npm run dev > "$run_dir/app.log" 2>&1 &
echo $! > "$run_dir/app.pid"
echo "Web app started in the background (pid $!). Log: $run_dir/app.log"
