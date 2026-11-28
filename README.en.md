<p align="center">
  <img src="docs/whaleasr.png" alt="WhaleASR mascot" width="240" />
</p>

# WhaleASR

**Local ASR dock for NAS, agents and Dify.**

[中文](README.zh.md) · [粤语](README.yue.md) · [English](README.en.md) · [日本語](README.ja.md) · [한국어](README.ko.md)

WhaleASR runs FunASR's SenseVoice / FSMN-VAD models on
[llama.cpp / GGUF](https://github.com/ggml-org/llama.cpp) and provides a fully
offline web service: upload audio or video and get text, SRT subtitles, and
structured JSON; long audio is split automatically; Agent Skill, Dify
(OpenAI-compatible), and container deployment are included.

> Unofficial project. Core inference is provided by upstream
> [FunASR runtime/llama.cpp](https://github.com/modelscope/FunASR/tree/main/runtime/llama.cpp);
> model weights follow the FunASR Model License. Keep the model names and sources.

## Supported languages

Model: [SenseVoiceSmall](https://www.modelscope.cn/models/iic/SenseVoiceSmall). The language
is detected automatically; no manual choice is needed in the web UI.

| Language | Code | Notes |
| --- | --- | --- |
| Chinese | `zh` | Mandarin |
| Cantonese | `yue` | Cantonese |
| English | `en` | English |
| Japanese | `ja` | Japanese |
| Korean | `ko` | Korean |

> The official SenseVoiceSmall checkpoint supports these five languages. The
> “50+ languages” mentioned in papers/promotions belongs to broader research and
> is not the stable support scope of this model or project. Mixed languages,
> accents, background music, and noise affect per-segment detection and accuracy.

The web UI is available in Chinese / Cantonese / English / Japanese / Korean. On the
first visit it picks a language from `navigator.language` (`zh-HK` / `zh-MO` map to
Cantonese), then persists the choice locally and in server settings. Locale packs live in
`whale_ASR_web/frontend/src/locales/` and are loaded on demand.

## Model accuracy (micro-CER)

micro-CER is a **character error rate**, calculated as `(substitutions + deletions + insertions) / reference characters`. **Lower is better**; 0% means a perfect transcript. It is not an accuracy score where higher is better.

Benchmark: 184 real Mandarin clips, `normalize_zh`, CPU 8 threads. micro-CER ↓:

| Model | micro-CER ↓ |
| --- | ---: |
| SenseVoiceSmall Q8 + FSMN-VAD (default) | 8.01% |
| Fun-ASR-Nano Q8 + FSMN-VAD | 8.30% |
| Paraformer Q8 + FSMN-VAD | 9.85% |

The same benchmark puts whisper.cpp at 22–31%. See [BENCHMARKS.md](whale_ASR_web/BENCHMARKS.md) for the full table, fp32/Q8 differences, methodology, and caveats. This is a Mandarin benchmark; it does not represent every language or recording condition.

## Realtime and rich text

- **Realtime transcription is not supported in this version.** Inference works on a
  complete audio file or on VAD / auto-split chunks. Uploads are queued and results
  return when a chunk finishes; there is no WebSocket / SSE streaming, so it is not
  suitable for live microphone dictation. The model itself is non-autoregressive CTC
  and single-chunk inference is fast, but this project's pipeline is offline batch
  processing. Upstream has pseudo-streaming options such as `streaming-sensevoice`
  (chunking + truncated attention), which this project has not integrated yet.
- **Rich-text metadata is available per task.** The upload area has an “Output rich-text
  metadata (this task only)” checkbox, and Settings can enable it by default. When on,
  the backend adds `--keep-tags` to the inference process and SenseVoiceSmall emits:

  ```text
  <|en|><|HAPPY|><|Speech|><|withitn|>text...
  ```

  WhaleASR parses these tags into structured fields: the transcript view shows
  `EN · HAPPY · BGM` badges; JSON and database `segments` keep
  `lang / emotion / event / itn / tags`. **SRT / TXT downloads can optionally include
  rich text**: plain text is the default, and checking “Rich download” writes the original
  `<|...|>` tags before each line. The Settings page includes a full “Rich-text tag
  reference”.

## Features

- **Fully offline**: audio never leaves your machine; CPU is enough.
- **Audio + video**: wav/mp3/flac work natively; m4a/aac/opus and mp4/mkv/mov need ffmpeg.
- **Automatic long-audio splitting**: split after 30 minutes by default, then merge timestamps.
- **Optional rich-text metadata**: language / emotion / audio-event tags per task, badges
  in the UI, optional rich SRT/TXT export, structured tags in JSON.
- **Multilingual UI**: Chinese / Cantonese / English / Japanese / Korean, auto-selected
  from the browser and persisted.
- **Multiple backends**: generic CPU / CPU AVX2 / Vulkan / CUDA; AVX2 and GPUs are
  auto-detected, with automatic fallback on failure.
- **SQLite built in**: accounts, sessions, API tokens, every transcription record, and
  resume checkpoints live in `whaleasr.db`.
- **Account password by default**: first launch forces a strong password and downloads a
  credentials TXT; CLI set/reset password is supported.
- **Auth on every endpoint by default**: only login/setup/health are exempt; API tokens
  are for ASR/Skill/Dify machine calls, while admin operations require a browser session.
- **Token management**: token records, revocation, and deletion live in SQLite; Skill
  export requires a valid token. A token's full value is shown only once at creation and
  tokens cannot perform admin operations.
- **Transcription history**: SQLite persists every task; play/seek, stop, retry, delete,
  and view segments/SRT/plain text.
- **Resume after restart**: queued/running tasks resume after a server restart; completed
  audio chunks are reused.
- **Web UI**: drag-and-drop upload (multi-file queue), queue progress, SRT/TXT/JSON
  downloads, environment check, cache management.
- **Agent Skill**: one-click `whaleasr-transcribe` generation, Python standard library only.
- **Dify**: OpenAI-compatible `/v1/audio/transcriptions`.
- **Docker**: Debian 13 with CPU/AVX2/Vulkan built in, plus SenseVoice/FSMN-VAD models; CUDA is an optional image.
- **NAS friendly**: PUID/PGID, separate data/model volumes, automatic cleanup by size/age.

## Layout

```text
whale_ASR/
├── engine/                 # Upstream inference binaries + SHA256SUMS
├── funasr-gguf/            # SenseVoice / FSMN-VAD models
├── whale_ASR_web/          # Web service (FastAPI)
│   ├── frontend/           # Frontend source (Vite + native ES modules, Node 24)
│   │   └── src/locales/    # zh / yue / en / ja / ko locale packs
│   ├── static/             # Prebuilt frontend (included in the repo)
│   └── build.bat / build.sh
├── integrations/dify/      # Dify integration docs and OpenAPI
├── run_dependence/         # In-container root install helper (Go, 127.0.0.1 only)
├── .env.dev / .env.dev.example  # Local dev ports etc. (read by run.bat / npm run dev)
├── Dockerfile
├── docker/
│   ├── Dockerfile.cuda
│   └── entrypoint.sh
└── docker-compose.yml
```

## Quick start

### Local / Windows

> End users do not need to build from source. See [GitHub Releases](https://github.com/jgostart/whale_ASR/releases/latest) or [download the Windows ZIP directly](https://github.com/jgostart/whale_ASR/releases/latest/download/WhaleASR-windows-x64-avx2-vulkan.zip); unzip it and run `WhaleASR.exe`.

```powershell
cd L:\whale_ASR\whale_ASR_web
uv sync
run.bat
# PORT comes from .env.dev in the repo root (default 12888)
```

`WHALEASR_HOST` / `PORT`, the frontend `WEB_DEV_PORT`, and the Vite proxy target
`WHALEASR_BACKEND` are configured in `.env.dev` at the repo root; see
`.env.dev.example` for a template.

The first launch forces administrator account setup with a strong password and downloads
a credentials TXT. Accounts, tokens, UI language, and transcription records are stored in
`whaleasr.db` / `settings.json`. To reset the password from the CLI:

```powershell
uv run main.py --set-password
uv run main.py --reset-password   # temporary password; must be changed after login
```

The frontend is prebuilt in `whale_ASR_web/static/`; running the service does not need
Node.js. After changing the frontend, run `whale_ASR_web/build.bat` (Windows) or
`./build.sh` (Linux/macOS).

### Engine and models

Put upstream FunASR release binaries in `engine/`:

- Windows: unzip `funasr-llamacpp-windows-x64-avx2.zip` / `-cpu.zip` / `-vulkan.zip`
  into `engine/funasr-llamacpp-windows-x64-*`
- Linux: keep `funasr-llamacpp-linux-x64*.tar.gz` (Docker builds prefer it), or unzip
  into `engine/funasr-llamacpp-linux-x64*` for local runs
- Verify: `engine/SHA256SUMS` matches the upstream release `SHA256SUMS`

Download: <https://github.com/modelscope/FunASR/releases>

Models:

```text
L:\whale_ASR\funasr-gguf\sensevoice-small-q8.gguf
L:\whale_ASR\funasr-gguf\fsmn-vad.gguf
```

Download from [SenseVoiceSmall-GGUF](https://huggingface.co/FunAudioLLM/SenseVoiceSmall-GGUF)
and [fsmn-vad-GGUF](https://huggingface.co/FunAudioLLM/fsmn-vad-GGUF); ModelScope mirrors
are available in China.

Binaries are auto-selected from `engine/`: AVX2 if available, otherwise generic CPU; a
Vulkan build is preferred when a hardware GPU is detected.

### Docker Hub quick start

The public `jgostart/whale_asr` image bundles the SenseVoiceSmall Q8 and FSMN-VAD GGUF models. No model download or `/models` mount is required.

```bash
docker pull jgostart/whale_asr:avx2
docker run -d --name whaleasr --restart unless-stopped \
  -p 12888:12888 \
  -v "$PWD/data:/data" \
  -e PUID=1000 -e PGID=1000 \
  jgostart/whale_asr:avx2
# open http://NAS-IP:12888
```

Tags: `avx2` (amd64, CPU + AVX2), `avx2_vulkan` (amd64, CPU + AVX2 + Vulkan), `arm64` (ARM64).
For Vulkan add `--device /dev/dri:/dev/dri --group-add video --group-add render`.

In mainland China, use a mirror prefix:

```bash
docker pull docker.1ms.run/jgostart/whale_asr:avx2
docker pull docker.xuanyuan.me/jgostart/whale_asr:avx2
```

If those mirrors are rate-limited, try `docker.1panel.live/jgostart/whale_asr:avx2`.

fnOS: open Docker → Registry → Settings (top right) → Acceleration source → Add `https://docker.1ms.run` (or `https://docker.xuanyuan.me`), drag it to the top, then click Save and restart Docker. You can also use the mirror prefix without changing system settings.

### Docker (Debian 13)

```bash
cd whale_ASR
# Cross-compile the root install helper on Windows first (the image COPYs it)
run_dependence\build.bat
docker compose up -d --build
# http://NAS-IP:12888
```

“Environment → Install with apt” in the web UI is forwarded by the Python backend to
`run_dependence`, which runs as root inside the container and executes the fixed command
`apt install ffmpeg -y` (after `apt-get update`). The helper listens only on `127.0.0.1`;
see `run_dependence/README.md`.

Models are mounted with `./funasr-gguf:/models:ro`; release images already bundle the models and do not need this mount. Builds prefer
`engine/funasr-llamacpp-linux-*.tar.gz`; otherwise the upstream release is downloaded and
SHA256-verified.

Vulkan (Intel/AMD iGPU) exposes `/dev/dri` in compose; for CUDA use:

```bash
docker compose --profile cuda up -d --build
```

## Backend detection

“Environment → Acceleration backend” shows AVX2, NVIDIA/CUDA, Vulkan devices, whether
all four binaries exist, and the backend actually selected. Priority:

```text
CUDA → Vulkan → AVX2 → CPU
```

AVX2 is enabled only when the CPU is verified to support it and the AVX2 binary exists;
otherwise it falls back to generic CPU. A failed GPU backend falls back automatically and
is disabled for 600 seconds to avoid crashing on every task. CPU mode explicitly warns
that it may be very slow.

## Agent Skill

“Skill export” generates `whaleasr-transcribe-skill.zip`; unzip it into:

```text
Claude Code : ~/.claude/skills/whaleasr-transcribe/
OpenCode    : ~/.config/opencode/skills/whaleasr-transcribe/
```

A valid API token is required (written into the skill's `config.json`). The server splits
long audio, so the agent does not need to. Choose the service URL for your scenario: LAN
IP for internal use; public IP or domain for internet use, preferably behind an HTTPS
reverse proxy.

## Dify

Dify uses the OpenAI-API-compatible Speech-to-Text endpoint:

```text
Base URL : http://NAS-IP:12888/v1
Model    : whisper-1
API Key  : an API token created on the Tokens page
```

See [`integrations/dify/README.md`](integrations/dify/README.md).

## HTTP API

| Method | Path | Description |
| --- | --- | --- |
| POST | `/upload` | Upload and transcribe |
| GET | `/task/{id}` | Task progress |
| GET | `/api/tasks` | SQLite transcription history |
| POST | `/api/tasks/{id}/stop` | Stop a task |
| POST | `/api/tasks/{id}/retry` | Retry a task |
| GET | `/api/tasks/{id}/export/{srt,txt}?rich=1` | Export plain or rich SRT/TXT |
| GET | `/download/{date}/{name}` | Download results |
| GET | `/api/env` | Environment / backend detection |
| GET/PUT | `/api/settings` | Settings (including `ui_language`) |
| GET/POST | `/api/tokens` | List / create tokens |
| POST | `/api/tokens/{id}/revoke` | Revoke a token |
| DELETE | `/api/tokens/{id}` | Delete a token |
| GET | `/api/storage` | Cache listing |
| POST | `/api/storage/cleanup` | Clean up cache |
| GET | `/api/skill.zip` | Download the Skill |
| POST | `/v1/audio/transcriptions` | OpenAI-compatible transcription (Dify) |
| GET | `/v1/models` | OpenAI-compatible model list (token required) |
| GET | `/health` | Health check (loopback is unauthenticated) |

Full details: [`whale_ASR_web/WEBUI.md`](whale_ASR_web/WEBUI.md).

## Upstream and licensing

- Inference runtime: [FunASR](https://github.com/modelscope/FunASR) (MIT) ·
  [llama.cpp](https://github.com/ggml-org/llama.cpp) (MIT)
- Models: SenseVoiceSmall / FSMN-VAD under the FunASR Model License; keep model names and sources
- ffmpeg is not bundled (GPL/LGPL); install it yourself and verify license compliance
- Project code license: [Apache License 2.0](LICENSE). Personal use, modification, and distribution are permitted; Apache 2.0 also permits commercial use. Commercial users are asked to contact the author for commercial authorization and support; see [COMMERCIAL.md](COMMERCIAL.md).

## Acknowledgments and further reading

WhaleASR's speech transcription is powered by [FunASR](https://github.com/modelscope/FunASR), Alibaba's open-source speech project. Thanks to the upstream team and open-source community for making speech recognition more accessible on personal computers and NAS devices.

If you are interested in large language models, explore [Qwen3.8-27B](https://www.modelscope.cn/models/Qwen/Qwen3.8-27B), or follow the Qwen4 series and future developments on the [Alibaba Cloud Qwen website](https://www.aliyun.com/product/qwen). After transcription, you can also give the text to your AI tool for summaries, analysis, and knowledge organization.
