#!/usr/bin/env sh
# Start WhaleASR, loading local dev settings from ../.env.dev when present.
set -eu
cd "$(dirname "$0")"

if [ -f ../.env.dev ]; then
  exec uv run --env-file ../.env.dev main.py "$@"
fi
exec uv run main.py "$@"
