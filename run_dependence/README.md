# run_dependence

容器内的 **root 安装助手**。它只做一件事：在 Debian/Ubuntu 上执行固定命令

```sh
apt install ffmpeg -y
```

（执行前会先跑一次固定的 `apt-get update`，因为部署镜像为了减小体积清空了
`/var/lib/apt/lists`。）

网页上的「apt 安装 ffmpeg」按钮不会直接调用它，链路是：

```text
浏览器「环境检测 → apt 安装」
        │
        ▼
Python 后端 /api/ffmpeg/install
        │  HTTP，127.0.0.1 + 令牌
        ▼
run_dependence（root）
        │  exec，固定参数，不经 shell
        ▼
apt install ffmpeg -y
```

## 安全边界

- 只允许监听回环地址：`127.0.0.1` / `::1` / `localhost`，填其它地址会直接拒绝启动。
- 只接受来自回环地址的请求（中间件二次校验）。
- 配置了 `DEPENDENCE_TOKEN` 时，`POST /install_ffmpeg` 必须带
  `X-Dependence-Token` 请求头。
- 请求体不会被当成命令、包名或参数使用；可执行命令硬编码在 `main.go` 里。
- 同一时间只允许一个安装任务，重复请求返回 `409`。

## 构建

本机 Windows 工具链（默认路径）：

```bat
cd run_dependence
build.bat
```

脚本使用 `E:\SDK\go1.27.4.windows-386\go\bin\go.exe`，交叉编译出
`bin\run_dependence-linux-amd64`（静态链接，无 CGO）。也可以手动执行：

```bat
set CGO_ENABLED=0
set GOOS=linux
set GOARCH=amd64
E:\SDK\go1.27.4.windows-386\go\bin\go.exe build -trimpath -ldflags "-s -w" -o bin\run_dependence-linux-amd64 .
```

Linux/macOS 上：

```sh
./build.sh
```

> `Dockerfile.deploy` 会 `COPY run_dependence/bin/run_dependence-linux-amd64`，
> 所以 `docker build` 前必须先构建一次。

## 运行

```sh
chmod +x bin/run_dependence-linux-amd64
sudo DEPENDENCE_TOKEN='请换成长随机串' ./bin/run_dependence-linux-amd64
```

默认监听 `127.0.0.1:12890`，可通过环境变量或 `-listen` 覆盖（仍必须是回环地址）。

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `DEPENDENCE_LISTEN` | `127.0.0.1:12890` | 监听地址，只接受回环地址 |
| `DEPENDENCE_TOKEN` | 空 | 安装接口令牌；为空时只依赖回环限制（会打印警告） |

## 接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/health` | 返回 `ok`、`root`、`busy`、`fixed_command` 等状态，无需令牌 |
| `POST` | `/install_ffmpeg` | 执行 `apt install ffmpeg -y`，返回 JSON 日志 |

请求示例：

```sh
curl -s http://127.0.0.1:12890/health

curl -s -X POST http://127.0.0.1:12890/install_ffmpeg \
  -H "X-Dependence-Token: $DEPENDENCE_TOKEN"
```

成功响应（节选）：

```json
{
  "ok": true,
  "method": "apt",
  "command": "apt install ffmpeg -y",
  "exit_code": 0,
  "elapsed_sec": 42.3,
  "log": "…apt 输出…",
  "ffmpeg_path": "/usr/bin/ffmpeg",
  "ffmpeg_version": "ffmpeg version 7.x"
}
```

## 与 WhaleASR 的集成

- `docker/entrypoint.sh` 在以 root 启动时拉起本服务，然后才 `gosu` 降权运行
  uvicorn；服务本身保持 root。
- entrypoint 每次启动随机生成 `DEPENDENCE_TOKEN`，并导出
  `DEPENDENCE_URL=http://127.0.0.1:12890` 给 Python 后端。
- `whale_ASR_web/media.py` 的 `can_install()` 会探测 `/health`；只有助手确实以
  root 运行时，网页上的 apt 按钮才可用。
- `POST /api/ffmpeg/install`（`method=apt`）优先转发到本服务；没有助手时退回
  原来的 root 直接执行逻辑，方便非容器部署。

## 测试

```bat
go test ./...
```
