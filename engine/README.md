# 推理引擎

离线/整段转写使用的是 FUNASR 官方预编译的 `llama-funasr-*` 二进制，下载地址：

https://github.com/modelscope/FunASR/releases

这些 CLI 二进制是**一次性的**：加载模型、转写一个文件、退出。它们不包含
WebSocket / stdin / 常驻服务模式，因此不能直接用于麦克风实时转写。

## 实时流式推理（可选）

实时转写需要 `sensevoice-server.exe`，它是同一个 FunASR llama.cpp / ggml
运行时里的常驻服务目标，仍然读取 `funasr-gguf/` 下的
`sensevoice-small-q8.gguf` 和 `fsmn-vad.gguf`：

- `WS /v1/realtime?intent=transcription`：增量 partial 文本 + FSMN-VAD 断句 final
- `POST /v1/audio/transcriptions`：普通 REST / SSE 文件转写
- `GET /health`、`GET /v1/models`

WhaleASR 会自动查找两个变体（也可以在设置里填写 `stream_bin`，或设置
`STREAM_BIN` / `STREAM_BIN_AVX2` 环境变量）：

```text
engine/sensevoice-server-windows-x64/sensevoice-server.exe          # SSE4.2 通用 CPU
engine/sensevoice-server-windows-x64-avx/sensevoice-server.exe      # AVX
engine/sensevoice-server-windows-x64-avx2/sensevoice-server.exe     # AVX2/FMA/F16C/BMI2
engine/sensevoice-server-linux-x64/sensevoice-server               # Linux 通用 CPU
engine/sensevoice-server-linux-x64-avx/sensevoice-server           # Linux AVX
engine/sensevoice-server-linux-x64-avx2/sensevoice-server          # Linux AVX2
```

设置项 `stream_backend`（环境变量 `STREAM_BACKEND`）有四个值：

- `auto`（默认）：按 AVX2 → AVX → 通用 CPU 自动选择。
- `cpu`：强制使用通用 CPU 版。
- `avx`：强制使用 AVX 版；CPU 不支持或文件不存在时回退。
- `avx2`：强制使用 AVX2 版；CPU 不支持或文件不存在时回退。

这个选择只影响实时转写，不影响 `inference_backend` 控制的整段上传转写。

### Windows 一键编译

需要 git、CMake、Visual Studio C++ 工具；默认同时编译通用 CPU、AVX、AVX2 三个版本：

```powershell
powershell -ExecutionPolicy Bypass -File scripts/build-sensevoice-server.ps1
# 只编译其中一个：
# ... -Variant cpu
# ... -Variant avx
# ... -Variant avx2
```

### Linux 一键编译

在 Linux 上运行（同一个固定 llama.cpp commit）：

```bash
./scripts/build-sensevoice-server.sh          # CPU + AVX + AVX2
./scripts/build-sensevoice-server.sh cpu      # 只编译通用 CPU
./scripts/build-sensevoice-server.sh avx      # 只编译 AVX
./scripts/build-sensevoice-server.sh avx2     # 只编译 AVX2
```

> 当前仓库里的 Windows 二进制是在本机（支持 AVX、但不支持 AVX2 的 Xeon E5-2650 v2）
> 上编译的：通用 CPU 版和 AVX 版已实测，AVX2 版按 `/arch:AVX2` 编译，需在支持 AVX2
> 的机器上运行。Linux 版未在 Windows 主机上编译/测试，请在 Linux 上运行上面的脚本。
>
> 本机 10 秒音频的 final 延迟：自动选择 AVX 约 4.6 秒；强制通用 CPU 约 7.9 秒。
> 因此 `auto` 在这类只支持 AVX 的机器上也会明显快于通用 CPU 版。

来源：[QwenAudio/SenseVoice](https://github.com/QwenAudio/SenseVoice) 的
`runtime/llama.cpp/sensevoice-server`，与上游 `llama-funasr-*` 使用同一套
ggml/SAN-M/CTC 实现和 GGUF 权重；编译脚本会固定 llama.cpp commit，并附带运行所需的
VC++ 运行库 DLL。

编译完成后重启 WhaleASR，打开「实时转写」标签页即可。首次连接会自动启动
`sensevoice-server`；WhaleASR 退出时会自动停止它。

> 注意：麦克风需要安全上下文。请通过 `http://127.0.0.1` / `localhost`
> 访问；局域网 IP 走 HTTP 时浏览器会拒绝麦克风，需要 HTTPS 反向代理。
