$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
$env:UV_CACHE_DIR = Join-Path (Get-Location) "build/uv-cache"
if (!(Test-Path whale_ASR_web/.venv/Scripts/python.exe)) {
    & uv venv --python 3.10 whale_ASR_web/.venv
    if ($LASTEXITCODE) { throw "Virtual environment creation failed" }
}
& uv pip install --python whale_ASR_web/.venv/Scripts/python.exe -r whale_ASR_web/requirements.txt "pyinstaller==6.22.3"
if ($LASTEXITCODE) { throw "Dependency installation failed" }
& npm.cmd --prefix whale_ASR_web/frontend ci
if ($LASTEXITCODE) { throw "Frontend dependency installation failed" }
& npm.cmd --prefix whale_ASR_web/frontend run build
if ($LASTEXITCODE) { throw "Frontend build failed" }
& whale_ASR_web/.venv/Scripts/python.exe -m PyInstaller --noconfirm --clean --onedir --contents-directory . --name WhaleASR --icon scripts/whaleasr.ico --paths whale_ASR_web --collect-all uvicorn --collect-all fastapi --collect-all pydantic --collect-all websockets --add-data "whale_ASR_web/static;static" scripts/windows-entry.py
if ($LASTEXITCODE) { throw "PyInstaller failed" }
foreach ($backend in @("avx2", "vulkan")) {
    $source = "engine/funasr-llamacpp-windows-x64-$backend"
    if (!(Test-Path "$source/llama-funasr-sensevoice.exe")) { throw "Missing engine: $source" }
    New-Item -ItemType Directory -Force "dist/WhaleASR/bin/$backend" | Out-Null
    Get-ChildItem -LiteralPath $source -File | Where-Object { $_.Extension -in @(".exe", ".dll") -or $_.Name -match "^(README|LICENSE|COPYING)" } | Copy-Item -Destination "dist/WhaleASR/bin/$backend" -Force
}
Get-ChildItem engine/funasr-llamacpp-windows-x64-cpu -File | Where-Object { $_.Extension -in @(".exe", ".dll") -or $_.Name -match "^(README|LICENSE|COPYING)" } | Copy-Item -Destination dist/WhaleASR/bin -Force
$streamVariants = @(
    @{ Source = "engine/sensevoice-server-windows-x64"; Dest = "dist/WhaleASR/bin" },
    @{ Source = "engine/sensevoice-server-windows-x64-avx"; Dest = "dist/WhaleASR/bin/avx" },
    @{ Source = "engine/sensevoice-server-windows-x64-avx2"; Dest = "dist/WhaleASR/bin/avx2" }
)
foreach ($variant in $streamVariants) {
    if (Test-Path "$($variant.Source)/sensevoice-server.exe") {
        New-Item -ItemType Directory -Force $variant.Dest | Out-Null
        Get-ChildItem $variant.Source -File | Where-Object { $_.Extension -in @(".exe", ".dll") } | Copy-Item -Destination $variant.Dest -Force
    }
}
foreach ($model in @("sensevoice-small-q8.gguf", "fsmn-vad.gguf")) {
    $source = "funasr-gguf/$model"
    if (!(Test-Path $source)) { throw "Missing model: $source" }
    New-Item -ItemType Directory -Force dist/WhaleASR/models | Out-Null
    Copy-Item $source "dist/WhaleASR/models/$model" -Force
}
Copy-Item LICENSE dist/WhaleASR/LICENSE.txt
Copy-Item docs/RELEASE.md dist/WhaleASR/README.md
Copy-Item funasr-gguf/README.md dist/WhaleASR/MODELS.md
Copy-Item engine/README.md dist/WhaleASR/ENGINE.md
New-Item -ItemType Directory -Force release | Out-Null
Compress-Archive -Path dist/WhaleASR -DestinationPath release/WhaleASR-windows-x64-avx2-vulkan.zip -Force

(Get-FileHash release/WhaleASR-windows-x64-avx2-vulkan.zip -Algorithm SHA256).Hash.ToLower() + "  WhaleASR-windows-x64-avx2-vulkan.zip" | Set-Content release/SHA256SUMS -Encoding ascii
