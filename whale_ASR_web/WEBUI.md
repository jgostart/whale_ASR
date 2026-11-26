# 鲸听 WhaleASR · 本地语音转写坞站

WhaleASR 是部署在 NAS / 本机上的离线语音转写服务。核心推理由上游
[FunASR runtime/llama.cpp](https://github.com/modelscope/FunASR/tree/main/runtime/llama.cpp)
的 `llama-funasr-sensevoice` 二进制完成；`whale_ASR_web/` 负责 Web 界面、
异步队列、格式转换、长音频切分、缓存管理、Agent Skill 和 Dify 接入。

项目根目录：

```text
whale_ASR/
├── engine/              # 上游 CPU / AVX2 / CUDA / Vulkan 二进制
├── funasr-gguf/         # SenseVoice / FSMN-VAD 模型
├── whale_ASR_web/       # 本 Web 服务
├── Dockerfile
├── docker-compose.yml
└── integrations/dify/   # Dify 接入说明
```

## 启动

```bash
cd whale_ASR/whale_ASR_web
uv run main.py
# 浏览器打开 http://127.0.0.1:12888
```

首次启动会自动创建 `settings.json`、`whaleasr.db`（SQLite）和 `storage/`。
账户密码默认开启：第一次打开网页会强制初始化管理员账户并设置强密码，成功后
自动下载 `whaleasr-账户密码.txt`。登录状态使用 HttpOnly Cookie 保存 7 天。

命令行管理账户（忘记密码时使用）：

```bash
python main.py --set-password            # 交互输入新密码
python main.py --reset-password          # 生成临时密码，下次登录强制修改
python main.py --create-token Dify       # 创建 API 令牌
python main.py --list-tokens
```

环境变量优先级高于 `settings.json`：

| 变量 | 作用 |
| --- | --- |
| `LLAMA_BIN` | CPU 通用版推理二进制路径 |
| `LLAMA_BIN_AVX2` | CPU AVX2 版推理二进制（可选） |
| `LLAMA_BIN_CUDA` | CUDA 版推理二进制（可选） |
| `LLAMA_BIN_VULKAN` | Vulkan 版推理二进制（可选） |
| `ASR_BACKEND` | `auto` / `cpu` / `avx2` / `cuda` / `vulkan`；不设置时由网页「设置 → 推理后端」决定；设置后会覆盖网页设置 |
| `MODEL_PATH` | SenseVoice GGUF 模型 |
| `VAD_PATH` | FSMN-VAD 模型 |
| `FFMPEG_BIN` / `FFPROBE_BIN` | 手动指定 ffmpeg / ffprobe |
| `BASE_DIR` | 缓存与输出根目录（容器里常用 `/data`） |
| `WHALEASR_DB` | SQLite 路径（默认在 settings.json 同目录） |
| `INFER_CONCURRENCY` | 推理 worker 数 |
| `ADMIN_TOKEN` | 旧版管理员令牌（自动迁移到令牌表，仍兼容） |
| `AUTH_ENABLED=0` / `WHALEASR_AUTH=off` | 显式关闭账户密码（仅限可信内网） |
| `SETTINGS_FILE` | 自定义 settings.json 路径 |
| `WHALEASR_HOST` / `PORT` | 后端监听地址与端口（默认 `0.0.0.0` / `12888`） |

## 本地开发配置（.env.dev）

仓库根目录的 `.env.dev` 统一保存本地开发参数，模板见 `.env.dev.example`：

| 变量 | 作用 |
| --- | --- |
| `WHALEASR_HOST` / `PORT` | 后端监听地址与端口（`run.bat` / `run.sh` 通过 `uv run --env-file` 加载） |
| `WEB_DEV_PORT` | Vite dev server 端口（默认 5173） |
| `WHALEASR_BACKEND` | Vite 代理目标（默认 `http://127.0.0.1:12888`） |
| `HOST_PORT` | `docker compose --env-file .env.dev up -d` 时的宿主机映射端口 |

启动后端：

```powershell
cd whale_ASR_web
run.bat
```

```bash
cd whale_ASR_web
./run.sh
```

命令行参数仍然优先，例如 `run.bat --port 9000`。

## 前端开发与构建（Node.js 24）

前端源码在 `whale_ASR_web/frontend/`（Vite + 原生 ES 模块，Node 24+），构建产物放在
`whale_ASR_web/static/`。运行服务只需要 Python，不需要安装 Node。

```bash
cd whale_ASR_web
./build.sh                 # Linux / macOS / fnOS
```

```bat
cd whale_ASR_web
build.bat                  :: Windows
```

本地开发（`npm run dev` 即 `vite --mode dev`，读取仓库根目录的 `.env.dev`）：

```bash
cd whale_ASR_web/frontend
npm install
npm run dev
```

dev server 端口取 `.env.dev` 的 `WEB_DEV_PORT`（默认 5173），`/api`、`/upload`、
`/task`、`/stats`、`/health` 代理到 `WHALEASR_BACKEND`（默认
`http://127.0.0.1:12888`）。

构建会生成 `static/index.html` 和带哈希的 `static/assets/*.js|*.css`；修改前端后重新
执行 `build.bat` / `build.sh` 即可，后端无需改动。

## 容器化（Debian 13）

默认镜像基于 **docker.1ms.run/debian:13**（等同 `debian:trixie`，可用
`--build-arg BASE_IMAGE=...` 覆盖），包含：

- 上游 CPU 基线 + AVX2 + Vulkan 三套二进制，运行时按硬件实测能力自动选择；
- Vulkan 运行库（Mesa / Vulkan loader），检测到硬件 GPU 时自动启用；
- Python venv、tini、gosu（支持 NAS 的 PUID/PGID）；
- **不含 ffmpeg**（许可证原因需使用者自行安装，见 `DEPLOY.md`）；
- amd64 默认三套二进制；arm64 构建只包含上游 arm64 CPU 二进制。

以下命令都在项目根目录 `whale_ASR/` 执行（Docker build context 就是根目录）。

模型不打进镜像，挂载到 `/models`：

```text
whale_ASR/
├── docker-compose.yml
├── Dockerfile
├── engine/              # 本地 Linux tar.gz 会优先用于构建；没有则自动下载
├── funasr-gguf/         # 挂载到容器 /models
│   ├── sensevoice-small-q8.gguf
│   └── fsmn-vad.gguf
├── whale_ASR_web/
└── data/                # 缓存、SRT、settings.json、whaleasr.db
```

```bash
docker compose up -d --build
# http://NAS-IP:12888
```

构建时会优先使用 `engine/funasr-llamacpp-linux-*.tar.gz`（离线/国内网络友好）；
如果本地没有这些文件，再从 GitHub Release 下载。下载地址可覆盖：

```bash
docker build \
  --build-arg GITHUB_BASE="https://ghproxy.net/https://github.com/modelscope/FunASR/releases/download" \
  -t whaleasr:latest .
```

多架构构建：

```bash
docker buildx build --platform linux/amd64,linux/arm64 -t whaleasr:latest .
```

Vulkan（Intel / AMD 核显或独显）需要在 compose 里放开 `/dev/dri`：

```yaml
devices:
  - /dev/dri:/dev/dri
group_add:
  - video
  - render
```

CUDA 是单独的镜像（上游没有 Linux CUDA 预编译，需要从源码构建）：

```bash
docker compose --profile cuda up -d --build
# 或
docker build -f docker/Dockerfile.cuda \
  --build-arg CUDA_ARCHITECTURES="86" \
  -t whaleasr:cuda .
```

> 镜像不预装 ffmpeg（许可证原因），由使用者自行安装并自行确认合规性；
> 模型权重遵循 FunASR Model License，需保留模型名称与来源。
>
> CUDA 镜像基于 NVIDIA 官方 CUDA 镜像（Ubuntu 24.04），不是 Debian 13。
> 原因是 Debian 13 的 `nvidia-cuda-toolkit` 是 CUDA 12.4，覆盖不到较新的
> 架构（如 Blackwell / sm_120）。CPU + Vulkan 镜像严格使用 Debian 13。
> 构建耗时会明显更长（需要编译 llama.cpp + ggml CUDA）。

`CUDA_ARCHITECTURES` 按显卡计算能力填写：Maxwell 5.2、Pascal 6.1、Turing 7.5、
Ampere 8.6、Ada 8.9、Blackwell 12.0。可以写多个，例如
`--build-arg CUDA_ARCHITECTURES="75;86;89;120"`，但构建时间会变长。

### 后端检测与回退

页面的「环境检测 → 加速后端」会显示：

- CPU 是否支持 AVX2 / AVX-512；
- 是否检测到 NVIDIA GPU、驱动版本、compute capability；
- 是否检测到硬件 Vulkan 设备（会排除 llvmpipe / lavapipe 软件设备）；
- CPU 通用 / CPU AVX2 / CUDA / Vulkan 四套二进制是否存在；
- 当前实际选中的后端，以及为什么回退。

选择顺序：

1. `ASR_BACKEND=auto`：CUDA → Vulkan → AVX2 → CPU，**只有硬件和二进制都存在才启用**；
2. `ASR_BACKEND=cpu|avx2|cuda|vulkan`：强制指定；不可用时自动回退 CPU；
   AVX2 只有在 CPU 实测支持时才可用；
3. GPU/AVX2 推理失败（驱动、显存、非法指令等）自动回退 CPU，并写入任务警告；
   同一后端在 600 秒内不再重试，避免每个任务都崩一次；
4. 回退到 CPU 时页面会明确提示「可能非常慢」，尤其在无 AVX2 的 NAS 上。

## 页面功能

### 1. 转写

- 拖拽音频或视频上传，后台异步队列处理。
- 支持一次选择/拖入多个文件，自动逐个加入服务端队列处理。
- 支持音频：`wav / mp3 / flac` 原生支持；`m4a / aac / opus / ogg / wma / amr`
  需要 ffmpeg。
- 支持视频：`mp4 / mkv / mov / avi / webm` 等，自动提取 16kHz 单声道音轨。
- 视频可选「提取音轨 + 转写」或「仅提取音频」。
- 可勾选「输出富文本情感」：本次上传附加语种、情感和音频事件标签，页面显示
  `EN · HAPPY · BGM` 徽标；JSON 保留 `lang / emotion / event / itn / tags`。
  SRT/TXT 默认纯文本，详情页勾选「下载富文本」后可导出带 `<|...|>` 标签的版本。
  设置页可设默认值，并提供富文本标签的逐项说明。
- 开始处理后，上传区已选择的文件会移入「处理进度」表格并清空，避免和下一次上传混淆。
- 界面支持中文 / 粤语 / 英语 / 日语 / 韩语，首次访问按浏览器语言自动选择
  （`zh-HK` / `zh-MO` 映射为粤语），切换后保存到本机并同步到服务器设置。
- 超过阈值（默认 **30 分钟**）自动切分为多段，逐段转写后合并时间戳。
- 输出：`.srt`、`.txt`、`.json`，原文件保留，提取的音频也可下载。
- 上传流式落盘并限制大小，不会把整个文件读进内存。
- 本次转写结果内嵌歌词式阅读器：播放时当前句高亮并自动滚动，点击任意句可跳转播放。
- 每次转写写入 SQLite；下方「转写记录」点击任意一行即可在**下方展开**转写原文，不再弹窗。
- 记录行左侧是播放/暂停图标；右侧可展开、停止、重试、删除。
- 详情提供「分段歌词 / SRT 原文 / 纯文本 / JSON」四种视图，SRT 原文同样跟随播放位置高亮。
- 播放器支持拖动进度、倍速与「跟随高亮」开关；同一时间只会播放一条记录或一份结果。
- 排队中/处理中的任务可以**停止**；手动停止的任务不会在重启后恢复。
- 服务崩溃或重启后，未手动停止的排队/运行任务会自动恢复，已完成的切分片段会复用。

### 2. 环境检测

页面会显示：

- ffmpeg / ffprobe 是否可用、路径、版本、来源；
- 没有 ffmpeg 时具体会失去哪些能力；
- llama 二进制、SenseVoice 模型、VAD 模型是否存在；
- 系统、架构、CPU 核心数、AVX2、Python、是否 Docker；
- 缓存占用、磁盘剩余、当前上限。

**一键安装 ffmpeg：**

| 方式 | 适用 | 说明 |
| --- | --- | --- |
| `download` | 任意平台（推荐） | 下载静态构建（Linux 默认 johnvansickle static，amd64 约 42MB，含 ffmpeg+ffprobe）解压到数据目录 `bin/`，**免 root、免 pip、不依赖系统 libav***，重建容器不丢；地址可用 `FFMPEG_DOWNLOAD_URL` 覆盖 |
| `apt` | Debian / Ubuntu / fnOS | 网页请求经 Python 后端转发给容器内以 root 运行的 `run_dependence`（仅监听 `127.0.0.1`），执行固定命令 `apt install ffmpeg -y`（安装前先 `apt-get update`，会拉整套 libav* 依赖）；无该助手时退回进程自身以 root 直接执行 |
| `pip` | 任意平台 | 安装 `imageio-ffmpeg`（wheel 自带静态 ffmpeg，无 ffprobe）。uv 虚拟环境没有 pip 时会自动回退到 `uv pip install`，需要 `/opt/venv` 对运行用户可写 |
| 手动路径 | 任意 | 填写后点击「保存并验证」，会执行 `ffmpeg -version` 校验 |

> 容器内安装会写进容器层，重建容器后丢失。本镜像不预装 ffmpeg（许可证原因），
> 想长期保留推荐把静态 `ffmpeg` 放到持久目录（如 `/data/bin/ffmpeg`）并设置
> `FFMPEG_BIN=/data/bin/ffmpeg`；若你自行分发的镜像允许 GPL/LGPL，也可以在
> 自己的派生 Dockerfile 里安装或 `uv pip install imageio-ffmpeg`。

> 网页安装会执行服务器命令。公网/多用户环境请务必保留账户密码登录，
> 不要关闭鉴权；安装、删除缓存和修改设置都需要登录或有效 API 令牌。

没有 ffmpeg 时：

- `wav / mp3 / flac` 仍可转写；
- `m4a / aac / opus` 等会返回 `415 ffmpeg_required`；
- 视频无法提取音轨；
- 无法读取 mp3/flac 时长，长音频不会切分，更容易超时。

### 3. 缓存管理

- 按日期目录列出所有文件、大小、类型、修改时间。
- 支持删除单个文件、删除整天。
- 可设置最大存储（MB）和最大保留时长（小时），保存后立即执行一次清理。
- 超出上限时按最旧优先删除：
  - 勾选「仅删除音频/视频」：保留 `.srt/.txt/.json`，只删媒体；
  - 不勾选：整组删除（媒体 + 文本）。
- 每次任务结束后和后台每 10 分钟自动执行一次策略。

### 4. Skill 导出

「Skill 导出」页填写服务地址，并**必须**选择一个在「令牌管理」中创建的有效令牌
（可先搜索），生成 `whaleasr-transcribe-skill.zip`，解压后放进 agent 的 skills 目录：

```text
Claude Code : ~/.claude/skills/whaleasr-transcribe/
OpenCode    : ~/.config/opencode/skills/whaleasr-transcribe/
```

服务地址提示：仅在内网使用时填内网 IP；如果需要在公网使用语音转文本，
填公网 IP 或域名，并确保服务端只通过 HTTPS/反向代理暴露，不要把明文 HTTP
直接暴露在公网。

生成的 skill：

- 只依赖 Python 标准库（`http.client` 手写 multipart，不需要 `requests`）；
- 服务端负责切分长音频，**agent 不需要切分**；
- 支持 `text / srt / json_txt / json_srt`；
- 对 `413 / 415 / 422 / 504 / 401` 给出可执行的错误说明；
- `config.json` 自动写入当前服务地址和选中的令牌；
- 后端会校验令牌必须存在、未吊销、未过期；没有令牌不能导出。

### 5. 令牌管理

- 令牌记录保存在 SQLite，支持创建、复制、吊销、删除；
- 可选有效期（天）和备注；
- **令牌只在创建时完整显示一次**，列表接口只返回掩码；需要再次使用时请新建令牌；
- 令牌用于 agent skill、Dify 和脚本；管理类操作（令牌/设置/密码/删除数据）仍要求
  浏览器登录会话，API 令牌不能执行；
- 旧版 `ADMIN_TOKEN` 会自动迁移为名为「旧版管理员令牌」的记录；
- 可在本页搜索名称/备注，并在 Skill 导出页按令牌 ID 直接下拉选择（原始令牌不会
  出现在 Skill 下载 URL 中）。

### 6. 账户与安全

- 账户密码默认开启，浏览器用 HttpOnly Cookie 维持登录；
- 登录页会先检测是否已初始化：已初始化时只显示登录表单，只能使用已有账户，不再显示新密码/确认密码；
- 页面右上角有「退出登录」，设置页也提供退出按钮；
- 登录表单带标准 `username` / `password` 字段和 autocomplete，浏览器可保存并自动填充；
- 首次打开强制设置强密码（至少 12 位，包含大小写、数字、符号中的 3 类）；
- 初始化或修改密码成功后自动下载 `whaleasr-账户密码.txt`；
- 登录页「忘记密码？」会提示在服务器执行 `python main.py --reset-password`；
- 设置页可修改密码、退出登录，也可显式关闭账户密码（仅建议可信内网）；
- 命令行 `--set-password` / `--reset-password` 可设置或重置密码。

### 7. 设置

- 自动切分开关、阈值、每段长度；
- 单段推理超时、并发 worker 数、最大上传；
- CPU 通用 / AVX2 / CUDA / Vulkan 二进制、模型 / VAD / 缓存目录、SQLite 路径；
- 是否允许网页安装 ffmpeg、是否启用账户密码；
- 是否默认输出富文本情感（语种 / 情感 / 音频事件），上传区仍可按任务单独勾选或取消；
- 富文本标签说明：语种 / 情感 / 音频事件 / 文本规范化的含义、示例，以及
  JSON、页面徽标和 SRT/TXT 富文本下载的区别；
- 界面语言（中文 / 粤语 / 英语 / 日语 / 韩语），保存到 `ui_language` 设置；
- 令牌在「令牌管理」页维护，不再写在设置里。

> 并发 worker 数修改后需要重启服务；每个 worker 会独立加载一份模型，
> 4GB 内存的 NAS 建议保持 `1`。

## HTTP API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/upload?get=status\|text\|down\|json_srt\|json_txt&wait=true&output=text\|audio` | 上传并转写；表单可带 `rich_text=1\|0` 覆盖默认富文本设置 |
| GET | `/task/{id}` | 查询任务进度 |
| GET | `/api/tasks?limit=&offset=&q=` | SQLite 转写记录 |
| GET | `/api/tasks/{id}` | 转写详情（分段 / SRT / 文本） |
| GET | `/api/tasks/{id}/audio` | 音频流（支持 Range，播放/拖动） |
| POST | `/api/tasks/{id}/stop` | 停止任务 |
| POST | `/api/tasks/{id}/retry` | 重新排队 |
| DELETE | `/api/tasks/{id}` | 删除记录（不删文件） |
| GET | `/api/tasks/{id}/export/{srt,txt}?rich=1` | 导出纯文本或带 `<|...|>` 标签的 SRT/TXT |
| GET | `/download/{date}/{name}` | 下载结果文件 |
| GET | `/api/env` | 环境检测（含 CUDA/Vulkan/AVX2 与当前后端） |
| POST | `/api/backend/reset` | 清除后端失败冷却，重新尝试硬件/AVX2 |
| GET/PUT | `/api/settings` | 读取/修改设置（含 `ui_language`） |
| GET | `/api/auth/status` | 登录状态 / 是否首次初始化 |
| POST | `/api/auth/setup` | 首次初始化管理员账户 |
| POST | `/api/auth/login` | 登录 |
| POST | `/api/auth/password` | 修改密码 |
| POST | `/api/auth/logout` | 退出登录 |
| GET/POST | `/api/tokens` | 令牌列表 / 创建 |
| POST | `/api/tokens/{id}/revoke` | 吊销令牌 |
| DELETE | `/api/tokens/{id}` | 删除令牌 |
| GET | `/api/ffmpeg` | ffmpeg 状态 |
| POST | `/api/ffmpeg/install` | `{"method":"apt"\|"pip"\|"download","url":"可选直链"}` |
| POST | `/api/ffmpeg/path` | `{"path":"/usr/bin/ffmpeg"}` |
| GET | `/api/storage` | 缓存列表 |
| DELETE | `/api/storage/file?date=&name=` | 删除文件 |
| DELETE | `/api/storage/day/{date}` | 删除整天 |
| POST | `/api/storage/cleanup` | `{"dry_run":true\|false}` |
| GET | `/api/skill.zip?base_url=&token_id=&timeout=` | 下载 skill（必须带有效令牌） |
| GET | `/api/skill/preview` | 预览 SKILL.md |
| GET | `/v1/models` | OpenAI 兼容模型列表（Dify 校验，需令牌） |
| POST | `/v1/audio/transcriptions` | OpenAI 兼容转写（Dify Speech-to-Text） |
| GET | `/stats` | 队列/统计 |
| GET | `/health` | 健康检查 |

`/upload` 的 `get=text` 返回纯文本，`get=down` 返回 SRT 文件流，
`get=json_txt` 返回 segments + SRT + 元数据，`get=json_srt` 只返回 SRT 文本。

账户密码默认开启后，浏览器通过 HttpOnly Cookie 鉴权；agent skill、Dify 和脚本使用
「令牌管理」中创建的令牌：`Authorization: Bearer <token>`。旧版 `X-Admin-Token`
请求头仍然兼容。

除登录/首次初始化/登录状态外，所有 API 都要求会话或有效令牌：
`/v1/models`、`/docs`、`/openapi.json`、`/redoc` 也已纳入鉴权；`/health` 仅允许
容器本机回环地址免鉴权（供 Docker HEALTHCHECK 使用），外部探活需携带令牌。
静态登录页保持公开，便于首次打开。

登录限流默认按直连 IP 计算，只有本机代理或 `TRUSTED_PROXIES` 环境变量里列出的
反向代理 IP 才会采信 `X-Forwarded-For`，避免客户端伪造该头绕过限流。例如：

```bash
TRUSTED_PROXIES=172.18.0.1,127.0.0.1
```

更敏感的操作只允许浏览器登录会话，API 令牌会被拒绝（`403 session_required`）：
令牌管理、修改密码、读写设置、网页安装 ffmpeg、环境/缓存/统计查询、
转写记录的列表与删除、下载缓存文件。
API 令牌只保留机器集成所需的最小接口：`/upload`、`/task/{id}`、
`/v1/models`、`/v1/audio/transcriptions`、`/api/skill.zip`、`/api/skill/preview`。
这样即使 agent skill 或 Dify 的令牌泄露，也不能借此新建令牌、关闭鉴权、
枚举服务器信息或删除数据。

## Dify 接入

Dify 使用 OpenAI-API-compatible 的 Speech-to-Text 提供方即可：

```text
Dify → 设置 → 模型供应商 → OpenAI-API-compatible
Base URL : http://NAS-IP:12888/v1
API Key  : 在 WhaleASR「令牌管理」页创建的 API 令牌
Model    : whisper-1
类型     : Speech-to-Text
```

服务端对应接口：

- `GET  /v1/models`
- `POST /v1/audio/transcriptions`（multipart：`file`、`model`，支持 `response_format=json|text|srt|verbose_json`；可选 `rich_text=1|0` 覆盖默认富文本设置）

详细说明和自定义工具 OpenAPI 文件见 `integrations/dify/`。

## 常见问题

**CPU 不支持 AVX2，但用了 avx2 二进制？**

环境检测页会给出警告；推理会报「非法指令」。请换用通用 x64 / cpu 版本二进制，
并在「设置」里更新路径。Windows 上：

- AVX2：`engine/funasr-llamacpp-windows-x64-avx2`
- 通用：`engine/funasr-llamacpp-windows-x64-cpu` 或 `engine/funasr-llamacpp-windows-x64`
- Linux：`engine/funasr-llamacpp-linux-x64-avx2` 或 `engine/funasr-llamacpp-linux-x64`

**中文/空格文件名无法识别？**

服务会自动把输入硬链接/复制成 ASCII 临时名，并以模型目录为 cwd 传相对路径，
规避 Windows C 运行时不支持非 ASCII 参数的问题。

**长音频一直排队/超时？**

调大「单段推理超时」，或减小「每段长度」；NAS 上建议每段 10–20 分钟。
没有 ffmpeg 时非 wav 音频无法切分，长文件更容易超时。

**容器里安装了 ffmpeg，重启就没了？**

正常。镜像出于许可证原因不预装 ffmpeg。持久做法是把静态 `ffmpeg` 放到挂载卷
（例如宿主机 `./data/bin/ffmpeg`）并设置 `FFMPEG_BIN=/data/bin/ffmpeg`，
或在页面「设置 → ffmpeg 路径」里填该路径。
