# WhaleASR 鲸听 — Debian 13 (trixie), CPU baseline + AVX2 + Vulkan.
# 不含 ffmpeg（许可证原因，由使用者自行安装）。
# CUDA 暂不适配 Docker（docker/Dockerfile.cuda 先保留，不参与默认构建）。
#
# 基础镜像默认走国内镜像站，与服务器上已有的
#   docker.1ms.run/debian:13  (3cda3ca472ce，等同 debian:trixie / debiantr)
# 是同一个镜像；本地已存在时 build 不会再联网拉取。
# 需要换成本地其它标签时覆盖 BASE_IMAGE 即可，例如：
#   docker build --build-arg BASE_IMAGE=debiantr -t whaleasr:latest .
#
# Build from the project root (this context contains whale_ASR_web/ and engine/):
#   docker build -t whaleasr:latest .
#
# Run:
#   docker run -d --name whaleasr -p 12888:12888 \
#     -v "$PWD/data:/data" -v "$PWD/funasr-gguf:/models:ro" \
#     whaleasr:latest
#
# Vulkan on Intel/AMD iGPU: add --device /dev/dri --group-add video --group-add render

# 基础镜像：默认用本地已有的国内镜像站标签，避免访问 docker.io。
ARG BASE_IMAGE=docker.1ms.run/debian:13

# ---------------------------------------------------------------- fetch bins
FROM ${BASE_IMAGE} AS assets

ARG UPSTREAM_TAG=v1.4.29
ARG GITHUB_BASE=https://github.com/modelscope/FunASR/releases/download
ARG TARGETARCH

RUN if [ -f /etc/apt/sources.list.d/debian.sources ]; then \
      sed -i 's|deb.debian.org|mirrors.aliyun.com|g' /etc/apt/sources.list.d/debian.sources; \
    fi \
    && apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl \
    && rm -rf /var/lib/apt/lists/*

# Local Linux tarballs under engine/ are used first (offline-friendly).
# If they are absent (fresh clone), the same assets are downloaded from GitHub.
COPY engine/ /engine/

RUN set -eux; \
    mkdir -p /out/cpu /out/avx2 /out/vulkan /tmp/dl; \
    if [ -f /engine/SHA256SUMS ]; then \
      cp /engine/SHA256SUMS /tmp/dl/SHA256SUMS; \
    else \
      curl -fsSL -o /tmp/dl/SHA256SUMS "${GITHUB_BASE}/${UPSTREAM_TAG}/SHA256SUMS"; \
    fi; \
    case "${TARGETARCH:-amd64}" in \
      amd64) \
        assets="funasr-llamacpp-linux-x64.tar.gz funasr-llamacpp-linux-x64-avx2.tar.gz funasr-llamacpp-linux-x64-vulkan.tar.gz" ;; \
      arm64) \
        assets="funasr-llamacpp-linux-arm64.tar.gz" ;; \
      *) echo "unsupported TARGETARCH: ${TARGETARCH}" >&2; exit 1 ;; \
    esac; \
    for asset in $assets; do \
      if [ -f "/engine/${asset}" ]; then \
        cp "/engine/${asset}" "/tmp/dl/${asset}"; \
      else \
        curl -fsSL -o "/tmp/dl/${asset}" "${GITHUB_BASE}/${UPSTREAM_TAG}/${asset}"; \
      fi; \
      (cd /tmp/dl && grep " ${asset}$" SHA256SUMS | sha256sum -c -); \
    done; \
    case "${TARGETARCH:-amd64}" in \
      amd64) \
        tar -xzf /tmp/dl/funasr-llamacpp-linux-x64.tar.gz -C /out/cpu; \
        tar -xzf /tmp/dl/funasr-llamacpp-linux-x64-avx2.tar.gz -C /out/avx2; \
        tar -xzf /tmp/dl/funasr-llamacpp-linux-x64-vulkan.tar.gz -C /out/vulkan ;; \
      arm64) \
        tar -xzf /tmp/dl/funasr-llamacpp-linux-arm64.tar.gz -C /out/cpu ;; \
    esac; \
    find /out -type f -name 'llama-funasr-*' -exec chmod 0755 {} +

# ------------------------------------------------------------------- runtime
FROM ${BASE_IMAGE} AS runtime

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    BASE_DIR=/data \
    SETTINGS_FILE=/data/settings.json \
    WHALEASR_DB=/data/whaleasr.db \
    MODEL_PATH=/models/sensevoice-small-q8.gguf \
    VAD_PATH=/models/fsmn-vad.gguf \
    PORT=12888 \
    HOME=/home/asr

# 引擎三套（CPU 基线 / AVX2 / Vulkan）都保留；ffmpeg 因许可证原因不预装。
# 缺 ffmpeg 时：wav/mp3/flac 可直接转写，m4a/aac/opus/ogg/wma/amr 与视频需要用户自行安装。
# 用户后续安装方式（详见 DEPLOY.md）：
#   1) docker exec -u root whaleasr apt-get update && apt-get install -y ffmpeg
#   2) 把静态 ffmpeg 放到宿主机 data/bin/，并设置 FFMPEG_BIN=/data/bin/ffmpeg（跨重建保留）
RUN if [ -f /etc/apt/sources.list.d/debian.sources ]; then \
      sed -i 's|deb.debian.org|mirrors.aliyun.com|g' /etc/apt/sources.list.d/debian.sources; \
    fi \
    && apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        python3 \
        python3-venv \
        tini \
        gosu \
        libgomp1 \
        libvulkan1 \
        mesa-vulkan-drivers \
        vulkan-tools \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/* /var/cache/apt/archives/*.deb

RUN python3 -m venv /opt/venv
COPY whale_ASR_web/requirements.txt /tmp/requirements.txt
RUN /opt/venv/bin/pip install --no-cache-dir \
        -i https://mirrors.tencent.com/pypi/simple \
        -r /tmp/requirements.txt

# /opt/venv 归 asr 所有：容器以非 root 运行，这样「环境检测」页的一键安装
# （pip install imageio-ffmpeg）才有权限写入，用户后续可自行装 ffmpeg。
RUN useradd --create-home --shell /usr/sbin/nologin --uid 1000 asr \
    && mkdir -p /data /models /app/bin \
    && chown -R asr:asr /data /app /opt/venv

WORKDIR /app
COPY whale_ASR_web/ /app
COPY --from=assets /out/cpu /app/bin/cpu
COPY --from=assets /out/avx2 /app/bin/avx2
COPY --from=assets /out/vulkan /app/bin/vulkan
# root 安装助手：仅监听容器内 127.0.0.1，供网页 apt 安装按钮使用。
# 构建前先在本地执行 run_dependence\build.bat。
COPY run_dependence/bin/run_dependence-linux-amd64 /usr/local/bin/run_dependence
COPY docker/entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod 0755 /usr/local/bin/run_dependence /usr/local/bin/entrypoint.sh \
    && chown -R asr:asr /app

VOLUME ["/data", "/models"]
EXPOSE 12888

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD /opt/venv/bin/python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/health' % os.environ.get('PORT','12888'), timeout=3)" || exit 1

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
