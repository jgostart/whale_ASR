# 发布准备

仓库：`jgostart/whale_asr`。Docker Hub 公开仓库 `jgostart/whale_asr` 已发布 `avx2`、`avx2_vulkan`、`arm64` 三个标签。

## 版本与在线更新包

版本号唯一来源是 `whale_ASR_web/version.json`（前端右上角、`/health`、`/api/system/info` 都读取它）。
发布新版本时：

1. 修改 `version.json` 与 `whale_ASR_web/pyproject.toml` 的版本号；
2. 在 `docs/releases/<version>.md` 写发布说明（`- ` 开头的行会显示在网页更新说明里）；
3. 执行 `python scripts/make_release.py`，生成 `dist/releases/` 下的
   `whaleasr-web-<version>.tar.gz`、`whaleasr-backend-<version>.tar.gz`、`latest.json`；
4. 用 `scripts/publish_release.sh` 上传到目标实例的 `/data/releases`，或任意静态服务器；
5. 「设置 → 版本与更新」填写更新源地址（支持固定域名），即可检查并一键升级。


## Windows x64

在项目根目录运行 `powershell -ExecutionPolicy Bypass -File scripts/build-windows.ps1`。
需要 Node.js 24+、uv 和 Python。脚本使用 PyInstaller 生成目录包，内置 AVX2、Vulkan 与通用 CPU 回退引擎，并打包 `funasr-gguf/` 下当前使用的 SenseVoiceSmall Q8 与 FSMN-VAD GGUF 模型；不包含 CUDA 和个人设置。
输出：`release/WhaleASR-windows-x64-avx2-vulkan.zip`。
解压后运行 `WhaleASR.exe`，默认端口 12888；占用时依次尝试后续端口，必要时由系统分配空闲端口。实际地址显示在窗口中。
Windows 服务就绪后按 Edge → Chrome → Firefox 顺序尝试已安装的浏览器，再尝试系统默认浏览器；`--no-browser` 可关闭自动打开。
启动异常写入 `startup-error.log`（目录不可写时落到临时目录的 WhaleASR 子目录），窗口保留至按回车。首次启动设置管理员密码。
这些桌面启动行为仅用于 Windows 发布程序，Docker / Linux 继续使用原服务启动方式。
SenseVoiceSmall Q8 与 FSMN-VAD 模型已随包放在 `models/` 目录，首次启动即可使用；如需更换模型，可在设置页填写其他 GGUF 路径。
数据和设置保存在可执行文件旁，请解压至可写目录。CUDA 从 FunASR releases 另行下载。

## Docker Hub

在安装 Go、Docker Buildx 的 Linux 主机执行 `sh scripts/docker-release.sh`，默认仅构建。
ARM64 需 ARM64 原生构建节点或预先配置 QEMU/binfmt。

| 标签 | 架构 | 引擎 |
| --- | --- | --- |
| avx2 | linux/amd64 | CPU + AVX2 |
| avx2_vulkan | linux/amd64 | CPU + AVX2 + Vulkan |
| arm64 | linux/arm64 | ARM64 CPU |

公开仓库为 `jgostart/whale_asr`。更新时先 `docker login`，再逐标签 `docker push` 或使用 `PUSH=1 sh scripts/docker-release.sh`。
镜像内置 `funasr-gguf/` 下的 SenseVoiceSmall Q8 与 FSMN-VAD 模型，不再需要 `/models` 卷；源码构建可传 `--build-arg INCLUDE_MODELS=0` 关闭。
保留 `/data` 数据卷，映射 `12888:12888`。Vulkan 额外映射 `/dev/dri`，加入 render 设备所属组；镜像不包含 ffmpeg。
国内网络可加 `docker.1ms.run/` 或 `docker.xuanyuan.me/` 前缀，或把镜像地址加入 Docker 的 `registry-mirrors`。

## 本轮验证（2026-11-27）

- Vite 前端构建、PyInstaller 构建、发布包启动、健康检查和静态页面通过。
- 原始通用 CPU 引擎完成 1 秒静音音频推理（退出码 0）。
- 本机原始和打包 AVX2 引擎均报 `0xc000001d`（非法指令）；Vulkan 在 GTX 950 上均报 `0xc0000005`。包内保留通用 CPU 引擎供回退，也可在设置中明确选择 CPU。
- 使用包内引擎与现有服务推理流程，AVX2 / Vulkan 失败后回退通用 CPU 均完成推理。
- AVX2 / Vulkan 加速路径仍需在目标硬件验证，本包为预发布候选。
- Docker Hub 私有仓库已创建，未推送镜像。飞牛默认 Docker 代理返回 401；备用源构建正在下载基础镜像。
- ARM64 安装助手已交叉编译；当前飞牛没有 ARM64 binfmt 模拟器，ARM64 镜像尚未实构建。

## Docker Hub 发布验证（2026-11-28）

- 公开仓库 `jgostart/whale_asr` 已删除旧标签并重新推送 `avx2`、`avx2_vulkan`、`arm64`；三个镜像都内置 SenseVoiceSmall Q8 与 FSMN-VAD，旧的无模型镜像已移除。
- 飞牛通过 `docker.1ms.run` 镜像源无凭据拉取 `avx2`，未挂载 `/models` 启动成功，健康检查和 OpenAI 兼容转写通过。
- `docker.1ms.run` 连续拉取后出现上游 429 限流；稍后重试或改用代理。`docker.xuanyuan.me` 免费节点实测 429「免费节点当前繁忙」，需要稍后重试或使用轩辕专业版。`docker.1panel.live` 实测可正常拉取，可作为备用前缀。
- `avx2_vulkan` 在无可用硬件 GPU 时回退 CPU；`arm64` 镜像在飞牛 QEMU 下验证过架构、模型和启动，`run_dependence` 与 `run_dependence-linux-arm64` 哈希一致。
