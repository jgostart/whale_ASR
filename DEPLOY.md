# WhaleASR 服务器部署说明（uv + Debian 13）


## Docker Hub 镜像

公开镜像仓库：`jgostart/whale_asr`。

| 标签 | 架构 | 引擎 |
| --- | --- | --- |
| `avx2` | linux/amd64 | CPU + AVX2 |
| `avx2_vulkan` | linux/amd64 | CPU + AVX2 + Vulkan |
| `arm64` | linux/arm64 | ARM64 CPU |

镜像已内置 SenseVoiceSmall Q8 与 FSMN-VAD 模型，无需下载模型或挂载 `/models`；不包含 ffmpeg。`/data` 仍需持久化。
国内网络可加 `docker.1ms.run/` 或 `docker.xuanyuan.me/` 前缀，或把 `https://docker.1ms.run` 加入 Docker 的 `registry-mirrors`。轩辕免费镜像可能返回 429 限流，失败时优先用 1ms。

```bash
docker pull jgostart/whale_asr:avx2
docker run -d --name whaleasr --restart unless-stopped \
  -p 12888:12888 \
  -v "$PWD/data:/data" \
  -e PUID=1000 -e PGID=1000 \
  jgostart/whale_asr:avx2
```

Vulkan 版额外挂载 GPU：

```bash
docker run -d --name whaleasr --restart unless-stopped \
  -p 12888:12888 \
  -v "$PWD/data:/data" \
  --device /dev/dri:/dev/dri --group-add video --group-add render \
  jgostart/whale_asr:avx2_vulkan
```

### 飞牛 fnOS 添加镜像加速

界面方式：打开 Docker → 镜像仓库 → 右上角「设置」→「加速源设置」→「添加」，填写 `https://docker.1ms.run`（或 `https://docker.xuanyuan.me`），备注可写「1ms」；确定后把新条目拖到列表最上方，点击「保存并重启 Docker」。

SSH 方式：先备份 `/etc/docker/daemon.json`，只在原配置中追加 `registry-mirrors`，不要清空已有的 `data-root`，然后执行 `systemctl restart docker`。校验：

```bash
docker info | grep -A 5 "Registry Mirrors"
docker pull jgostart/whale_asr:avx2
```

实测（2026-11-28）：飞牛通过 `docker.1ms.run` 镜像源无凭据拉取 `avx2` 成功；连续拉取后可能遇到上游 429 限流，稍后重试即可。`docker.xuanyuan.me` 免费节点实测返回 429「免费节点当前繁忙」，需要稍后重试或使用轩辕专业版。`docker.1panel.live/jgostart/whale_asr:avx2` 实测可正常拉取，可作为备用前缀。

## 部署位置

| 项目 | 值 |
| --- | --- |
| 部署目录 | `/opt/whale_ASR` |
| 基础镜像 | `docker.1ms.run/debian:13`（`3cda3ca472ce`） |
| 应用镜像 | `whaleasr:uv` |
| 容器名 | `whaleasr` |
| 容器端口 | `12888` → 宿主机 `12888` |
| root 安装助手 | `run_dependence`，仅监听容器内 `127.0.0.1:12890`，由 entrypoint 以 root 启动 |
| 数据目录 | `/opt/whale_ASR/data` → `/data` |
| 模型目录 | `/opt/whale_ASR/funasr-gguf` → `/models`（只读） |
| Python | Debian 13 自带 CPython 3.13.5 |
| 环境管理 | `uv 0.13.10`，虚拟环境 `/opt/venv` |

镜像里只包含：

- **Python 后端**：FastAPI + uvicorn（由 `uv sync --frozen` 按 `uv.lock` 安装）
- **引擎**：FunASR llama.cpp 的 CPU 通用版 + AVX2 版（`/app/bin/cpu`、`/app/bin/avx2`）
- **前端**：`whale_ASR_web/static/` 已构建产物

**未预装 ffmpeg**（许可证原因，不随镜像分发）。`wav / mp3 / flac` 原生可用；
`m4a / aac / opus / ogg / wma / amr` 和视频（mp4/mkv/mov…）需要使用者自行安装
ffmpeg，安装方式见下文「自行安装 ffmpeg」。

## 常用命令

```bash
cd /opt/whale_ASR

# 状态 / 日志
docker compose -f docker-compose.deploy.yml ps
docker logs -f whaleasr

# 停止 / 启动 / 重启
docker compose -f docker-compose.deploy.yml down
docker compose -f docker-compose.deploy.yml up -d
docker compose -f docker-compose.deploy.yml restart

# 重新构建（改了代码后）
# 注意：镜像会 COPY run_dependence/bin/run_dependence-linux-amd64，
# 本地改了 Go 助手后先执行 run_dependence\build.bat 再 build。
docker compose -f docker-compose.deploy.yml build
docker compose -f docker-compose.deploy.yml up -d
```

容器内环境检查：

```bash
docker exec whaleasr uv --version
docker exec whaleasr /opt/venv/bin/python -c "import fastapi,uvicorn;print(fastapi.__version__,uvicorn.__version__)"
docker exec whaleasr ls -l /app/bin/cpu /app/bin/avx2 /models
```

## 环境变量（Dockerfile.deploy）

| 变量 | 值 |
| --- | --- |
| `UV_PROJECT_ENVIRONMENT` | `/opt/venv` |
| `UV_DEFAULT_INDEX` | `https://mirrors.tencent.com/pypi/simple` |
| `UV_PYTHON_DOWNLOADS` | `never`（直接用系统 Python 3.13） |
| `BASE_DIR` / `SETTINGS_FILE` / `WHALEASR_DB` | `/data` 下 |
| `MODEL_PATH` | `/models/sensevoice-small-q8.gguf` |
| `VAD_PATH` | `/models/fsmn-vad.gguf` |
| `PORT` | `12888`（容器内监听端口） |
| `HOST_PORT` | `12888`（compose 宿主机映射端口） |
| `WHALEASR_HOST` | `0.0.0.0`（容器内一般不用改） |

> 本地开发端口等参数统一放在仓库根目录 `.env.dev`（模板 `.env.dev.example`）。
> 用 Docker 部署时可用 `docker compose --env-file .env.dev up -d` 一并加载。
>
> 推理后端默认 `auto`；在网页「设置 → 推理后端」选择后会写入
> `/data/settings.json` 并在刷新后保持。若在 compose/环境变量里显式设置
> `ASR_BACKEND`，它会覆盖网页设置（适合强制固定后端）。
>
> `uv.lock` 里记录的是 `files.pythonhosted.org` 的绝对地址，构建时会临时替换成
> 腾讯 PyPI 镜像地址，仍按锁文件里的 sha256 校验；仓库里的 `uv.lock` 不会被改动。

## 访问

浏览器打开 `http://127.0.0.1:12888`。管理员账户已初始化，
`/health` 在初始化后返回 401（需登录或携带令牌），属正常现象。

网页右上角显示当前版本号；「设置 → 版本与更新」可以检查并一键升级。

## 在线更新

前后端更新包由 `/releases` 静态目录提供（默认 `/data/releases`，即宿主机
`./data/releases`）。发布流程：

```bash
# 1. 本地构建前端 + 打包（版本号来自 whale_ASR_web/version.json）
python scripts/make_release.py

# 2. 上传到某个实例的 /releases（也可以自己用 nginx/对象存储托管）
sh scripts/publish_release.sh root@124.223.200.162:/opt/whale_ASR/data/releases

# 3. 网页「设置 → 版本与更新」填写更新源，例如：
#    http://<发布服务器>:12888/releases
#    或固定域名 https://example.com/whaleasr/releases
```

更新器会：

1. 读取 `latest.json`，比较版本号；
2. 下载前端/后端包并校验 `sha256`；
3. 备份当前版本到 `/data/updates/backup-<旧版本>-<时间>`（保留最近 5 份）；
4. 替换 `/app` 下的 Python 后端与 `/app/static` 前端；
5. 在容器内自动退出，由 `restart: unless-stopped` 拉起新版本。

也可以不用网页，直接在服务器上检查：

```bash
docker exec whaleasr /opt/venv/bin/python -c "import sys; sys.path.insert(0,'/app'); import updater, json; print(json.dumps(updater.check_for_update('http://<发布源>/releases'), ensure_ascii=False, indent=2))"
```

宿主机源码部署可用 `scripts/update-server.sh` 重建镜像（会先备份镜像和源码）：

```bash
sh scripts/update-server.sh /opt/whale_ASR
```

> 注意：网页在线更新修改的是容器内 `/app`，与宿主机 `/opt/whale_ASR` 源码相互
> 独立；下次执行 `docker compose build` 会以宿主机源码为准。需要长期保持时，
> 请同步更新宿主机源码，或直接把 `/releases` 包作为唯一发布来源。



服务器命令行重置/设置密码：

```bash
docker exec -it whaleasr /opt/venv/bin/python main.py --reset-password
```

## 自行安装 ffmpeg

镜像里不预装 ffmpeg（GPL/LGPL 许可证原因，避免随镜像分发）。三种装法：

**1. 临时装进运行中的容器**（容器重建后丢失，适合先验证功能）

```bash
docker exec -u root whaleasr apt-get update
docker exec -u root whaleasr apt-get install -y --no-install-recommends ffmpeg
docker exec whaleasr ffmpeg -version
```

**2. 页面一键装**

- **apt 安装**：「环境检测 → apt 安装」由 Python 后端转发给容器内的 root 助手
  `run_dependence`。助手只监听 `127.0.0.1:12890`，执行固定命令
  `apt install ffmpeg -y`（安装前会先 `apt-get update`），浏览器无法直接访问；
  令牌由 entrypoint 每次启动随机生成。该方式装进容器，重建容器后需重装。
- **下载静态版（推荐，免 root / 免 pip）**：会把静态 ffmpeg 下到数据目录
  `/data/bin/` 并自动写入设置；重启/重建容器都保留，不需要 root，也不拉系统
  libav* 依赖。国内访问 GitHub 慢时，可先设置 `FFMPEG_DOWNLOAD_URL` 指向镜像直链。

也可以选 pip 方式（`imageio-ffmpeg`，装进 `/opt/venv`）；镜像里 `/opt/venv`
已归 `asr` 用户所有，entrypoint 启动时也会按 PUID/PGID 再 chown 一次。
注意：该方式只带 `ffmpeg`，没有 `ffprobe`。

**3. 持久方式（推荐）：挂载静态 ffmpeg**

把静态编译的 `ffmpeg` 放到宿主机 `data/bin/ffmpeg`（`/data` 已是持久卷），
然后在 compose 里加环境变量，重建容器也不会丢：

```yaml
    environment:
      FFMPEG_BIN: "/data/bin/ffmpeg"
      FFPROBE_BIN: "/data/bin/ffprobe"   # 可选
```

也可以在页面「设置 → ffmpeg 路径」里直接填 `/data/bin/ffmpeg`，
效果与 `FFMPEG_BIN` 相同。

> 使用者自行安装/分发的 ffmpeg 需自行确认许可证合规性。

## 引擎 / 模型

- 引擎来自 `engine/funasr-llamacpp-linux-x64*.tar.gz`（上游 FunASR v1.4.29）。
- 模型：`funasr-gguf/sensevoice-small-q8.gguf`、`fsmn-vad.gguf`（随部署目录上传，
  sha256 已校验）。
- 当前只部署 CPU / AVX2；服务器无 GPU，未复制 Vulkan/CUDA 二进制。
  `/api/env` 会显示实际选中的后端。
