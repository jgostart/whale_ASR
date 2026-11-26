@echo off
rem Cross-compile the root install helper for Linux.
rem The Go toolchain is the one used by this workspace; override with GOEXE if needed.
setlocal
cd /d "%~dp0"

set "GOEXE=E:\SDK\go1.27.4.windows-386\go\bin\go.exe"
if not exist "%GOEXE%" set "GOEXE=go"

if not exist bin mkdir bin

set CGO_ENABLED=0
set GOOS=linux
set GOARCH=amd64

echo [run_dependence] building linux/amd64 with %GOEXE%
"%GOEXE%" build -trimpath -ldflags "-s -w" -o bin\run_dependence-linux-amd64 .
if errorlevel 1 exit /b 1

echo [run_dependence] output: %~dp0bin\run_dependence-linux-amd64
exit /b 0
