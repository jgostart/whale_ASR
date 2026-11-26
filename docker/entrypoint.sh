#!/bin/sh
set -eu

PUID="${PUID:-1000}"
PGID="${PGID:-1000}"
DATA_DIR="${BASE_DIR:-/data}"
PORT="${PORT:-12888}"

mkdir -p "$DATA_DIR"

# CPU variants: AVX2 and baseline are two separate upstream binaries.
# Expose both, let the Python resolver pick AVX2 only when /proc/cpuinfo says so.
if [ -z "${LLAMA_BIN:-}" ]; then
  if [ -x /app/bin/cpu/llama-funasr-sensevoice ]; then
    export LLAMA_BIN=/app/bin/cpu/llama-funasr-sensevoice
  elif [ -x /app/bin/avx2/llama-funasr-sensevoice ]; then
    export LLAMA_BIN=/app/bin/avx2/llama-funasr-sensevoice
  fi
fi
if [ -z "${LLAMA_BIN_AVX2:-}" ] && [ -x /app/bin/avx2/llama-funasr-sensevoice ]; then
  export LLAMA_BIN_AVX2=/app/bin/avx2/llama-funasr-sensevoice
fi

# GPU binaries are optional; the Python resolver only selects them when the
# matching hardware is also visible inside the container.
if [ -x /app/bin/cuda/llama-funasr-sensevoice ]; then
  export LLAMA_BIN_CUDA=/app/bin/cuda/llama-funasr-sensevoice
fi
if [ -x /app/bin/vulkan/llama-funasr-sensevoice ]; then
  export LLAMA_BIN_VULKAN=/app/bin/vulkan/llama-funasr-sensevoice
fi

if [ "$(id -u)" = "0" ]; then
  # NAS-friendly PUID/PGID remap. Ignore failures on read-only images.
  groupmod -o -g "$PGID" asr 2>/dev/null || true
  usermod -o -u "$PUID" asr 2>/dev/null || true
  chown -R "$PUID:$PGID" "$DATA_DIR" 2>/dev/null || true
  # Keep the venv writable for the "one-click install ffmpeg" (pip/uv) path,
  # even when PUID/PGID differ from the build-time 1000:1000.
  chown -R "$PUID:$PGID" /opt/venv 2>/dev/null || true

  # Loopback-only root helper for the web page's "apt install ffmpeg" button.
  # It starts as root, while uvicorn below drops to asr via gosu.  The browser
  # request goes: page -> Python backend -> 127.0.0.1 -> this service -> apt.
  if [ -x /usr/local/bin/run_dependence ]; then
    DEPENDENCE_LISTEN="${DEPENDENCE_LISTEN:-127.0.0.1:12890}"
    if [ -z "${DEPENDENCE_TOKEN:-}" ]; then
      DEPENDENCE_TOKEN="$(head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n')"
    fi
    export DEPENDENCE_LISTEN DEPENDENCE_TOKEN
    export DEPENDENCE_URL="${DEPENDENCE_URL:-http://${DEPENDENCE_LISTEN}}"
    /usr/local/bin/run_dependence &
  fi

  exec gosu "$PUID:$PGID" /usr/bin/tini -- /opt/venv/bin/python -m uvicorn main:app \
    --host 0.0.0.0 --port "$PORT"
fi

exec /usr/bin/tini -- /opt/venv/bin/python -m uvicorn main:app \
  --host 0.0.0.0 --port "$PORT"
