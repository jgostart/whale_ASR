<p align="center">
  <img src="docs/whaleasr.png" alt="鲸听 WhaleASR 形象" width="240" />
</p>

# 鲸听 WhaleASR

**本地语音转写坞站 · Local ASR dock for NAS, agents and Dify.**

[中文](README.zh.md) · [粤语](README.yue.md) · [English](README.en.md) · [日本語](README.ja.md) · [한국어](README.ko.md)

WhaleASR 把 FunASR 的 SenseVoice / FSMN-VAD 模型跑在
[llama.cpp / GGUF](https://github.com/ggml-org/llama.cpp) 上，提供一个完全离线的
Web 服务：上传音频或视频，自动转写为文本、SRT 字幕和结构化 JSON；长音频自动
切分；一键导出 Agent Skill、Dify tool （OpenAI 兼容）和容器化部署。

> 非官方项目。核心推理由上游
> [FunASR runtime/llama.cpp](https://github.com/modelscope/FunASR/tree/main/runtime/llama.cpp)
> 提供；模型权重遵循 FunASR Model License，请保留模型名称与来源。

推理引擎基于 [modelscope/FunASR](https://github.com/modelscope/FunASR) 的 llama.cpp runtime。
支持 **Windows x86-64（AVX2 / Vulkan）、Linux x86-64 Docker、Linux ARM64 Docker**（不含 32 位 x86）。
项目计划开源：[jgostart/whale_ASR](https://github.com/jgostart/whale_ASR)。

## 模型说明

以下根据 [SenseVoice 官方说明](https://github.com/FunAudioLLM/SenseVoice) 整理：
SenseVoice 提供语音识别、语种识别、情感识别和音频事件检测能力。
本项目使用 SenseVoiceSmall，支持中文、粤语、英语、日语和韩语，采用非自回归结构。
富文本输出可包含情感与音频事件标签；FSMN-VAD 用于语音活动检测和分段。
模型能力不等同于本网页已实现的功能，当前服务以文件离线转写为主。

## 推理引擎与发布版本

在「设置 → 推理后端」选择自动 / AVX2 / Vulkan / CUDA / CPU，并配置对应引擎路径。
当前上游预编译 CUDA 引擎仅提供 Windows 版本；由于体积较大，Windows 发布包不内置 CUDA。
可手动下载，或点击设置页的官方下载入口，解压后填写 CUDA 可执行文件路径。
[FunASR 引擎下载](https://github.com/modelscope/FunASR/releases)。

Windows 发布包使用 PyInstaller，内置 AVX2 与 Vulkan 引擎，并包含 SenseVoiceSmall Q8 与 FSMN-VAD 模型。
Docker Hub 已发布公开镜像 `jgostart/whale_asr`，提供 `avx2`、`avx2_vulkan`、`arm64` 三种标签，拉取与运行见 [DEPLOY.md](DEPLOY.md)。

## 下一版本计划

- 对 NAS 内已有的音频或视频直接生成转写文本。

## 支持的语言

模型：[SenseVoiceSmall](https://www.modelscope.cn/models/iic/SenseVoiceSmall)，自动识别语种，网页端无需手动选择。

| 语言 | 代码 | 说明 |
| --- | --- | --- |
| 中文 | `zh` | 普通话 |
| 粤语 | `yue` | 粤语 |
| 英语 | `en` | 英语 |
| 日语 | `ja` | 日语 |
| 韩语 | `ko` | 韩语 |

> 官方发布的 SenseVoiceSmall checkpoint 支持上述 5 种语言；论文/宣传中的 “50+ 语言”
> 属于更广泛的研究范围，不等同于本模型或本项目的稳定支持范围。混合语种、口音、
> 背景音乐和噪声会影响逐段语种判断与识别准确率。

网页界面同样提供中文 / 粤语 / 英语 / 日语 / 韩语五种语言：首次访问会根据
`navigator.language` 自动选择（`zh-HK` / `zh-MO` 映射为粤语），切换后保存到本机并同步到服务器设置。
语言包位于 `whale_ASR_web/frontend/src/locales/`，按需动态加载。

## 模型准确率（micro-CER）

micro-CER 是**字符错误率**，计算方式为 `(替换 + 删除 + 插入) / 参考字符数`。**越低越好**，0% 表示完全正确；它不是越大越好的准确率指标。

以下为 184 条中文普通话音视频的 micro-CER（`normalize_zh` 口径，CPU 8 线程，越低越好）：

| 模型 | micro-CER ↓ |
| --- | ---: |
| SenseVoiceSmall Q8 + FSMN-VAD（本项目默认） | 8.01% |
| Fun-ASR-Nano Q8 + FSMN-VAD | 8.30% |
| Paraformer Q8 + FSMN-VAD | 9.85% |

同口径 whisper.cpp 为 22%–31%。完整对比、fp32/Q8 差异、测试方法和限制见 [BENCHMARKS.md](whale_ASR_web/BENCHMARKS.md)。这是中文基准，不能直接代表所有语言和录音场景。

## 实时与富文本

- **实时转写：可选支持。** 需要额外编译官方的 `sensevoice-server`（同一套 FunASR
  llama.cpp 运行时和 GGUF 模型），步骤见 [engine/README.md](engine/README.md)。编译后
  WhaleASR 会自动启动它，并在「实时转写」页通过 WebSocket 返回 partial 文本和 VAD 断句
  final；设置里可以选择自动 / 通用 CPU / AVX / AVX2。默认的 `llama-funasr-*` CLI 仍是一次性批处理，不影响整段上传转写。麦克风需要
  安全上下文（`localhost` 或 HTTPS）。
- **富文本情感：已支持按任务开启。** 上传区可勾选「输出富文本情感（仅当前任务有效）」，
  设置页可以设置是否默认开启。开启后后端会给推理进程加 `--keep-tags`，
  SenseVoiceSmall 输出类似：

  ```text
  <|en|><|HAPPY|><|Speech|><|withitn|>text...
  ```

  WhaleASR 会把标签解析为结构化字段：页面分段和详情显示 `EN · HAPPY · BGM`
  徽标；JSON 和数据库 `segments` 保留 `lang / emotion / event / itn / tags`。
  **SRT / TXT 下载可以选择是否包含富文本**：默认纯文本，勾选「下载富文本」后
  每句前会写回原始 `<|...|>` 标签。设置页的「富文本标签说明」给出了逐项解释。

## 特性

- **完全离线**：音频不上传云端，CPU 即可运行。
- **音频 + 视频**：wav/mp3/flac 原生支持；m4a/aac/opus 和 mp4/mkv/mov 等需要 ffmpeg。
- **长音频自动切分**：默认超过 30 分钟切分，逐段转写后合并时间戳。
- **富文本情感（可选）**：按任务勾选或设置默认开启，输出语种 / 情感 / 音频事件标签，
  页面显示徽标，SRT/TXT 可选富文本，JSON 保留结构化标签。
- **多语言界面**：中文 / 粤语 / 英语 / 日语 / 韩语，按浏览器自动选择并持久化。
- **多后端**：CPU 通用版 / CPU AVX2 / Vulkan / CUDA；自动检测 AVX2 与 GPU，失败自动回退。
- **内置 SQLite**：账户、会话、API 令牌、每次转写记录与断点全部保存在 `whaleasr.db`。
- **默认账户密码**：首次打开强制设置强密码并下载凭据 TXT；支持命令行设置/重置密码。
- **默认全接口鉴权**：除登录/首次初始化/健康检查外都需要会话或令牌；令牌仅用于
  ASR/Skill/Dify 等机器接口，管理类操作只允许浏览器登录会话。
- **令牌管理**：令牌记录、吊销、删除都在 SQLite；Skill 导出必须选择有效令牌。
  令牌只在创建时完整显示一次，且不能执行管理类操作（需浏览器登录）。
- **转写记录**：SQLite 持久化每次转写，可播放/拖动进度、停止、重试、删除记录，并查看分段/SRT/纯文本。
- **断点续传**：服务重启后自动恢复排队中/运行中的任务，已完成的音频分段会复用。
- **Web UI**：拖拽上传（支持多文件自动排队）、队列进度、SRT/TXT/JSON 下载、环境检测、缓存管理。
- **Agent Skill**：网页一键生成 `whaleasr-transcribe`，只依赖 Python 标准库。
- **Dify**：提供 OpenAI 兼容的 `/v1/audio/transcriptions`。
- **Docker**：Debian 13，镜像内置 CPU/AVX2/Vulkan 和 SenseVoice/FSMN-VAD 模型；CUDA 为可选镜像。
- **NAS 友好**：PUID/PGID、数据/模型分卷、按容量/时长自动清理。

## 目录结构

```text
whale_ASR/
├── engine/                 # 上游推理二进制 + SHA256SUMS
├── funasr-gguf/            # SenseVoice / FSMN-VAD 模型
├── whale_ASR_web/          # Web 服务（FastAPI）
│   ├── frontend/           # 前端源码（Vite + 原生 ES 模块，Node 24）
│   │   └── src/locales/    # zh / yue / en / ja / ko 语言包
│   ├── static/             # 前端构建产物（已随仓库提供）
│   └── build.bat / build.sh
├── integrations/dify/      # Dify 接入说明和 OpenAPI
├── run_dependence/         # 容器内 root 安装助手（Go，仅监听 127.0.0.1）
├── .env.dev / .env.dev.example  # 本地开发端口等配置（run.bat / npm run dev 读取）
├── Dockerfile
├── docker/
│   ├── Dockerfile.cuda
│   └── entrypoint.sh
└── docker-compose.yml
```

## 快速开始

### 本机 / Windows

> 普通用户无需从源码构建。可在 [GitHub Releases](https://github.com/jgostart/whale_ASR/releases/latest) 查看发布说明，或 [直接下载 Windows ZIP](https://github.com/jgostart/whale_ASR/releases/latest/download/WhaleASR-windows-x64-avx2-vulkan.zip)；解压后运行 `WhaleASR.exe`。

```powershell
cd L:\whale_ASR\whale_ASR_web
uv sync
run.bat
# 端口取仓库根目录 .env.dev 的 PORT（默认 12888）
```

`WHALEASR_HOST` / `PORT`、前端 `WEB_DEV_PORT`、Vite 代理目标 `WHALEASR_BACKEND` 都在
仓库根目录的 `.env.dev` 中配置，模板见 `.env.dev.example`。

首次打开会强制初始化管理员账户并设置强密码，成功后浏览器会自动下载凭据 TXT。
账户、令牌、界面语言和转写记录保存在 `whaleasr.db` / `settings.json`。
忘记密码时可在命令行重置：

```powershell
uv run main.py --set-password
uv run main.py --reset-password   # 生成临时密码，登录后强制修改
```

前端已经构建好放在 `whale_ASR_web/static/`，运行服务不需要 Node.js。
修改前端后执行 `whale_ASR_web/build.bat`（Windows）或 `./build.sh`（Linux/macOS）。

### 引擎和模型

`engine/` 放上游 FunASR Release 的二进制：

- Windows：解压 `funasr-llamacpp-windows-x64-avx2.zip` / `-cpu.zip` / `-vulkan.zip`
  到 `engine/funasr-llamacpp-windows-x64-*`
- Linux：保留 `funasr-llamacpp-linux-x64*.tar.gz`（Docker 构建会优先使用），
  本地运行可解压到 `engine/funasr-llamacpp-linux-x64*`
- 校验：`engine/SHA256SUMS` 与上游 Release 的 `SHA256SUMS` 一致

下载地址：<https://github.com/modelscope/FunASR/releases>

模型放在：

```text
L:\whale_ASR\funasr-gguf\sensevoice-small-q8.gguf
L:\whale_ASR\funasr-gguf\fsmn-vad.gguf
```

可从 [SenseVoiceSmall-GGUF](https://huggingface.co/FunAudioLLM/SenseVoiceSmall-GGUF)
和 [fsmn-vad-GGUF](https://huggingface.co/FunAudioLLM/fsmn-vad-GGUF) 下载，
国内可用 ModelScope 镜像。

二进制默认从 `engine/` 自动选择：有 AVX2 用 AVX2，否则用通用 CPU 版本；
Vulkan 版存在且检测到硬件 GPU 时会优先使用。

### Docker Hub 一键运行

公开镜像 `jgostart/whale_asr` 已内置 SenseVoiceSmall Q8 与 FSMN-VAD GGUF 模型，无需下载模型，也不需要挂载 `/models`。

```bash
docker pull jgostart/whale_asr:avx2
docker run -d --name whaleasr --restart unless-stopped \
  -p 12888:12888 \
  -v "$PWD/data:/data" \
  -e PUID=1000 -e PGID=1000 \
  jgostart/whale_asr:avx2
# 浏览器打开 http://NAS-IP:12888
```

标签：`avx2`（amd64，CPU + AVX2）、`avx2_vulkan`（amd64，CPU + AVX2 + Vulkan）、`arm64`（ARM64）。
Vulkan 版追加 `--device /dev/dri:/dev/dri --group-add video --group-add render`。

国内网络可改用镜像前缀：

```bash
docker pull docker.1ms.run/jgostart/whale_asr:avx2
docker pull docker.xuanyuan.me/jgostart/whale_asr:avx2
```

若以上镜像限流，可使用 `docker.1panel.live/jgostart/whale_asr:avx2`。

飞牛 fnOS：打开 Docker → 镜像仓库 → 右上角「设置」→「加速源设置」→「添加」，填 `https://docker.1ms.run`（或 `https://docker.xuanyuan.me`），确定后拖到列表首位，点「保存并重启 Docker」。也可以只在使用时加镜像前缀，不修改系统设置。

### Docker（Debian 13）

```bash
cd whale_ASR
# 先在 Windows 本地交叉编译 root 安装助手（镜像会 COPY 该文件）
run_dependence\build.bat
docker compose up -d --build
# http://NAS-IP:12888
```

网页「环境检测 → apt 安装」会经 Python 后端转发给容器内以 root 运行的
`run_dependence`，执行固定命令 `apt install ffmpeg -y`（安装前自动
`apt-get update`）。该服务只监听 `127.0.0.1`，详见 `run_dependence/README.md`。

模型通过 `./funasr-gguf:/models:ro` 挂载；发布镜像已内置模型，不需要该挂载。构建时优先使用
`engine/funasr-llamacpp-linux-*.tar.gz`，没有则从上游 Release 下载并校验 SHA256。

Vulkan（Intel/AMD 核显）在 compose 中放开 `/dev/dri`；CUDA 使用：

```bash
docker compose --profile cuda up -d --build
```

## 后端检测

「环境检测 → 加速后端」会显示 AVX2、NVIDIA/CUDA、Vulkan 设备、四套二进制是否存在，
以及当前实际选中的后端。选择顺序：

```text
CUDA → Vulkan → AVX2 → CPU
```

AVX2 只有在 CPU 实测支持且 AVX2 版二进制存在时才启用；否则自动回退通用 CPU 版。
GPU 推理失败会自动回退，并临时禁用该后端 600 秒，避免每个任务重复崩溃。
CPU 模式会明确提示“可能非常慢”。

## Agent Skill

Web 页面「Skill 导出」生成 `whaleasr-transcribe-skill.zip`，解压到：

```text
Claude Code : ~/.claude/skills/whaleasr-transcribe/
OpenCode    : ~/.config/opencode/skills/whaleasr-transcribe/
```

导出时必须选择一个有效 API 令牌（会写入 skill 的 `config.json`）；服务端负责切分
长音频，agent 不需要再切分。服务地址按使用场景填写：仅内网使用填内网 IP；
需要从公网使用时填公网 IP 或域名，并建议通过 HTTPS 反向代理访问。

## Dify

Dify 使用 OpenAI-API-compatible 的 Speech-to-Text：

```text
Base URL : http://NAS-IP:12888/v1
Model    : whisper-1
API Key  : 在「令牌管理」页创建的 API 令牌
```

详见 [`integrations/dify/README.md`](integrations/dify/README.md)。

## HTTP API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/upload` | 上传并转写 |
| GET | `/task/{id}` | 任务进度 |
| GET | `/api/tasks` | SQLite 转写记录 |
| POST | `/api/tasks/{id}/stop` | 停止任务 |
| POST | `/api/tasks/{id}/retry` | 重试任务 |
| GET | `/api/tasks/{id}/export/{srt,txt}?rich=1` | 导出纯文本或富文本 SRT/TXT |
| GET | `/download/{date}/{name}` | 下载结果 |
| GET | `/api/env` | 环境 / 后端检测 |
| GET/PUT | `/api/settings` | 设置（含 `ui_language`） |
| GET/POST | `/api/tokens` | 令牌列表 / 创建 |
| POST | `/api/tokens/{id}/revoke` | 吊销令牌 |
| DELETE | `/api/tokens/{id}` | 删除令牌 |
| GET | `/api/storage` | 缓存列表 |
| POST | `/api/storage/cleanup` | 清理缓存 |
| GET | `/api/skill.zip` | 下载 Skill |
| POST | `/v1/audio/transcriptions` | OpenAI 兼容转写（Dify） |
| GET | `/v1/models` | OpenAI 兼容模型列表（需令牌） |
| GET | `/health` | 健康检查（本机回环免鉴权） |

完整说明见 [`whale_ASR_web/WEBUI.md`](whale_ASR_web/WEBUI.md)。

## 上游与许可

- 推理运行时：[FunASR](https://github.com/modelscope/FunASR)（MIT）·
  [llama.cpp](https://github.com/ggml-org/llama.cpp)（MIT）
- 模型：SenseVoiceSmall / FSMN-VAD，遵循 FunASR Model License，需保留模型名称与来源
- ffmpeg 不随镜像分发（GPL/LGPL），由使用者自行安装并自行确认许可合规
- 本项目代码许可证：[Apache License 2.0](LICENSE)。个人可自由使用、修改和分发；Apache 2.0 本身允许商用。商用请先联系作者确认商用授权与支持，详见 [COMMERCIAL.md](COMMERCIAL.md)。

## 致谢与延伸阅读

WhaleASR 的语音转写能力依托阿里巴巴开源语音项目 [FunASR](https://github.com/modelscope/FunASR)。感谢上游团队与开源社区，让语音识别能够更方便地运行在个人电脑和 NAS 上。

如果你也对大语言模型感兴趣，不妨看看 [Qwen3.8-27B](https://www.modelscope.cn/models/Qwen/Qwen3.8-27B)，或通过[阿里云千问官网](https://www.aliyun.com/product/qwen)关注 Qwen4 系列及后续进展。语音转写之后，也可以把文本交给你使用的 AI，进一步总结、分析和整理知识。
