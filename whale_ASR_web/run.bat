@echo off
rem Start WhaleASR, loading local dev settings from ..\.env.dev when present.
setlocal
cd /d "%~dp0"

if exist "..\.env.dev" (
  uv run --env-file "../.env.dev" main.py %*
) else (
  uv run main.py %*
)
