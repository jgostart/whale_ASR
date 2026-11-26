@echo off
rem Build the WhaleASR web frontend with Node.js 24+.
rem Output goes to ..\static\ (served by FastAPI).
setlocal
cd /d "%~dp0"

where node >nul 2>nul
if errorlevel 1 (
  echo [build] Node.js 24+ not found. Install it from https://nodejs.org/ and retry.
  exit /b 1
)

pushd frontend
if not exist node_modules (
  echo [build] Installing frontend dependencies...
  call npm install
  if errorlevel 1 goto :fail
)
echo [build] Building frontend...
call npm run build
if errorlevel 1 goto :fail
popd

echo [build] Done. Frontend written to static\.
exit /b 0

:fail
popd
echo [build] Build failed.
exit /b 1
