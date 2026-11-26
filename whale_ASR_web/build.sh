#!/usr/bin/env sh
# Build the WhaleASR web frontend with Node.js 24+.
# Output goes to ../static/ (served by FastAPI).
set -eu
cd "$(dirname "$0")"

if ! command -v node >/dev/null 2>&1; then
  echo "[build] Node.js 24+ not found. Install it from https://nodejs.org/ and retry." >&2
  exit 1
fi

cd frontend
if [ ! -d node_modules ]; then
  echo "[build] Installing frontend dependencies..."
  npm install
fi
echo "[build] Building frontend..."
npm run build
echo "[build] Done. Frontend written to static/."
