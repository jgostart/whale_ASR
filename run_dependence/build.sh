#!/usr/bin/env sh
# Build the root install helper for Linux.
set -eu
cd "$(dirname "$0")"

GOEXE="${GOEXE:-go}"
mkdir -p bin

CGO_ENABLED=0 GOOS=linux GOARCH=amd64 \
  "$GOEXE" build -trimpath -ldflags "-s -w" -o bin/run_dependence-linux-amd64 .

echo "[run_dependence] output: $(pwd)/bin/run_dependence-linux-amd64"
