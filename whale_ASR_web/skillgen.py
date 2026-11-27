"""Generate a portable, stdlib-only agent skill as a zip download."""

from __future__ import annotations

import io
import json
import zipfile
from typing import Optional

SKILL_NAME = "whaleasr-transcribe"

SKILL_MD = """---
name: whaleasr-transcribe
description: >
  Transcribe local audio/video to text, SRT subtitles, or structured JSON using a
  self-hosted WhaleASR (鲸听) service. Use when the user asks to 录音转文字、语音转写、
  会议记录、音频/视频生成字幕，或把视频转成音频。Long audio is split by the server,
  so never split files inside the agent.
---

# 音频 / 视频转文字（WhaleASR 鲸听）

- 服务地址：`__BASE_URL__`
- 接口文档：`__BASE_URL__/docs`
- 文件上传到你配置的 WhaleASR 服务进行转写；如果把文本交给云端 AI，总结与分析由该 AI 服务处理。

> **不要在 agent 侧切分音频。** 服务端会在时长超过阈值（默认 30 分钟）时自动
> 切分、逐段转写并合并时间戳。你只需要调用一次脚本。

## 开始使用：安装或临时调用

你可以对支持本地文件和 Python 执行的 AI 说：“请用这个 Skill 分析这段录音 / 会议 / 视频在说什么，总结重点、结论和待办事项。”
WhaleASR 负责转写，AI 在取得转写文本后进行总结与分析；请勿把 AI 的推断当作录音原话。

也可临时使用：解压后让 AI 阅读本目录的 SKILL.md，再按说明执行脚本，无需长期安装。
普通聊天窗口可能不支持本地文件访问或 Python 执行，需要使用具有相应能力的 AI 工具。

### 网络与地址提醒

- AI 执行脚本的机器必须能访问 `__BASE_URL__`。没有公网入口时，默认仅同一局域网可用；配置 VPN 或内网穿透后也可远程连接。
- 有公网 IP 还需保证端口或 HTTPS 反向代理可达；域名本身不提供网络穿透。
- 服务地址写在 config.json 中，不会跟随网页地址自动变化。建议固定 IP、DHCP 地址保留或稳定域名；IP / 端口变化后，修改配置或重新生成。
- 压缩包含访问令牌，只交给可信的 AI 工具。临时使用后可在「令牌管理」吊销。

## 一、配置

`config.json` 与本文件同级（已随压缩包生成，通常无需修改）：

```json
{
  "base_url": "__BASE_URL__",
  "token": "__TOKEN__",
  "timeout": 1800
}
```

也可用环境变量覆盖：`ASR_BASE_URL`、`ASR_TOKEN`。

`token` 填服务端「令牌管理」页创建的 API 令牌。导出 Skill 时后端会强制校验
令牌必须存在、未吊销、未过期，因此 `config.json` 里始终会带一个有效令牌。

## 二、用法

```bash
# 纯文本，默认输出到源文件旁边：录音.txt
python scripts/asr_transcribe.py "录音.m4a"

# SRT 字幕到指定目录
python scripts/asr_transcribe.py "录音.m4a" --format srt -o "字幕/"

# 结构化 JSON（segments + text）
python scripts/asr_transcribe.py "会议.mp4" --format json_txt

# 批量
python scripts/asr_transcribe.py a.mp3 b.wav c.m4a --format text -o "out/"

# 同时打印到终端
python scripts/asr_transcribe.py "录音.m4a" --print
```

| `--format` | 输出 | 说明 |
| --- | --- | --- |
| `text`（默认） | `.txt` | 纯文本，无时间戳 |
| `srt` | `.srt` | 标准 SRT 字幕 |
| `json_txt` | `.json` | segments + SRT + 元数据 |
| `json_srt` | `.json` | 仅 SRT 文本 |

常用参数：`--timeout 1800`、`--base-url`、`--token`、`--config`、`-o/--output`。

## 三、服务端能力

- 支持音频：wav / mp3 / flac（无需 ffmpeg）；m4a / aac / opus / ogg / wma / amr
  等（服务端需安装 ffmpeg）。
- 支持视频：mp4 / mkv / mov / avi / webm 等，服务端自动提取音轨。
- 超过 30 分钟的音频自动切分，返回的时间戳已合并，无需二次处理。
- 上传大小与保留策略由服务端设置决定。

## 四、错误处理

| 状态 | 含义 | agent 应该怎么做 |
| --- | --- | --- |
| 413 | 文件超过服务端上限 | 告知用户上传大小限制，建议压缩/截取或调大服务端 `max_upload_mb` |
| 415 `ffmpeg_required` | 该格式需要 ffmpeg，但服务端没装 | 告诉用户打开 `__BASE_URL__/static/index.html` 的「环境检测」页一键安装 ffmpeg（apt 或 pip），或先转成 wav/mp3/flac |
| 415 `unsupported_format` | 扩展名不在支持列表 | 告知用户支持的格式，并建议先转成 wav/mp3/flac |
| 422 `ffmpeg_failed` | 文件损坏/编码异常/扩展名不符 | 让用户检查文件能否正常播放，必要时重新导出 |
| 504 | 单段推理超时 | 调大 `--timeout`，或在服务端调大单段超时/减小切分长度 |
| 401 | 令牌无效 | 检查 `config.json` 的 `token`，或联系服务管理员 |

## 五、安装到 agent

把整个 `whaleasr-transcribe` 目录放到 agent 的 skills 目录即可，例如：

```text
Claude Code : ~/.claude/skills/whaleasr-transcribe/
OpenCode    : ~/.config/opencode/skills/whaleasr-transcribe/
```

安装后无需联网安装依赖：脚本只使用 Python 标准库。
"""

SCRIPT = r'''#!/usr/bin/env python3
"""Upload local audio/video to a self-hosted WhaleASR (鲸听) service. Stdlib only."""

from __future__ import annotations

import argparse
import http.client
import json
import os
import sys
import urllib.parse
import uuid
from pathlib import Path

if sys.platform == "win32":
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(encoding="utf-8")
        except Exception:
            pass

SKILL_DIR = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = SKILL_DIR / "config.json"
DEFAULT_TIMEOUT = 1800

MODE_GET = {
    "text": "text",
    "srt": "down",
    "json_txt": "json_txt",
    "json_srt": "json_srt",
}
MODE_EXT = {
    "text": ".txt",
    "srt": ".srt",
    "json_txt": ".json",
    "json_srt": ".json",
}


class HttpError(Exception):
    def __init__(self, status, body, content_type=""):
        super().__init__(body)
        self.status = status
        self.body = body
        self.content_type = content_type


def load_config(path):
    target = Path(path) if path else DEFAULT_CONFIG
    if target.is_file():
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except ValueError as exc:
            raise SystemExit(f"配置文件解析失败: {target} ({exc})")
    return {}


def resolve_settings(args):
    cfg = load_config(args.config)
    base_url = (
        args.base_url
        or os.getenv("ASR_BASE_URL")
        or cfg.get("base_url")
        or ""
    ).rstrip("/")
    token = args.token or os.getenv("ASR_TOKEN") or cfg.get("token") or ""
    timeout = args.timeout or int(cfg.get("timeout") or DEFAULT_TIMEOUT)
    if not base_url:
        raise SystemExit(
            "缺少服务地址：请填写 config.json 的 base_url，或使用 --base-url / ASR_BASE_URL。"
        )
    if not token:
        raise SystemExit(
            "缺少 API 令牌：请在「令牌管理」创建令牌，并填写 config.json 的 token，"
            "或使用 --token / ASR_TOKEN。"
        )
    return base_url, token, timeout


def upload(base_url, file_path, mode, token, timeout):
    parsed = urllib.parse.urlsplit(base_url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise SystemExit(f"服务地址必须形如 http://host:port，当前为: {base_url}")

    conn_class = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
    conn = conn_class(parsed.hostname, parsed.port, timeout=timeout)

    boundary = "----asr" + uuid.uuid4().hex
    filename = Path(file_path).name
    head = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        "Content-Type: application/octet-stream\r\n\r\n"
    ).encode("utf-8")
    tail = f"\r\n--{boundary}--\r\n".encode("utf-8")
    total = len(head) + os.path.getsize(file_path) + len(tail)
    query = urllib.parse.urlencode({"get": MODE_GET[mode], "wait": "true"})
    target = (parsed.path.rstrip("/") or "") + "/upload?" + query

    conn.putrequest("POST", target)
    conn.putheader("Content-Type", f"multipart/form-data; boundary={boundary}")
    conn.putheader("Content-Length", str(total))
    if token:
        conn.putheader("Authorization", f"Bearer {token}")
    conn.endheaders()
    conn.send(head)
    with open(file_path, "rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            conn.send(chunk)
    conn.send(tail)

    response = conn.getresponse()
    body = response.read()
    status = response.status
    content_type = response.getheader("Content-Type", "") or ""
    conn.close()
    if status != 200:
        raise HttpError(status, body.decode("utf-8", "ignore"), content_type)
    return body, content_type


def explain_error(exc):
    body = exc.body or ""
    try:
        data = json.loads(body)
    except ValueError:
        data = None
    detail = data.get("detail", data) if isinstance(data, dict) else None
    if isinstance(detail, dict):
        code = detail.get("code") or ""
        message = detail.get("message") or detail.get("msg") or body
        hint = detail.get("hint") or ""
        prefix = f"[{exc.status}" + (f" {code}" if code else "") + "]"
        return prefix + " " + str(message) + (("\n提示：" + str(hint)) if hint else "")
    if isinstance(detail, str):
        return f"[{exc.status}] {detail}"
    return f"[{exc.status}] {body[:800]}"


def save_result(body, content_type, source, mode, output):
    ext = MODE_EXT[mode]
    src = Path(source)
    if output:
        out = Path(output)
        if str(output).endswith(("/", "\\")) or out.is_dir():
            out = out / (src.stem + ext)
    else:
        out = src.with_name(src.stem + ext)
    out.parent.mkdir(parents=True, exist_ok=True)

    if mode == "text":
        text = body.decode("utf-8", "ignore")
        if "application/json" in content_type:
            try:
                data = json.loads(text)
                if isinstance(data, dict):
                    text = data.get("text") or data.get("srt_text") or text
            except ValueError:
                pass
        out.write_text(str(text), encoding="utf-8")
    else:
        out.write_bytes(body)
    return out


def main():
    parser = argparse.ArgumentParser(description="上传本地音频/视频到 WhaleASR 鲸听并保存转写结果")
    parser.add_argument("media", nargs="+", help="一个或多个音频/视频文件")
    parser.add_argument("--format", choices=sorted(MODE_EXT), default="text",
                        help="输出格式：text(默认) / srt / json_txt / json_srt")
    parser.add_argument("-o", "--output", help="输出文件或目录；默认与源文件同目录同名")
    parser.add_argument("--base-url", help="服务地址，默认读取 config.json")
    parser.add_argument("--token", help="API token（可选）")
    parser.add_argument("--config", help="配置文件路径")
    parser.add_argument("--timeout", type=int, help="等待完成的秒数，默认 1800")
    parser.add_argument("--print", dest="print_text", action="store_true", help="同时打印文本")
    args = parser.parse_args()

    for item in args.media:
        if not Path(item).is_file():
            raise SystemExit(f"文件不存在: {item}")

    if args.output and len(args.media) > 1 and not (
        str(args.output).endswith(("/", "\\")) or Path(args.output).is_dir()
    ):
        raise SystemExit("处理多个文件时，--output 必须是目录")

    base_url, token, timeout = resolve_settings(args)

    for item in args.media:
        try:
            body, content_type = upload(base_url, item, args.format, token, timeout)
        except HttpError as exc:
            raise SystemExit(explain_error(exc))
        except (OSError, http.client.HTTPException) as exc:
            raise SystemExit(f"请求失败: {exc}")
        out = save_result(body, content_type, item, args.format, args.output)
        print(f"[OK] {item} -> {out}")
        if args.print_text and args.format == "text":
            print(out.read_text(encoding="utf-8").strip())


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
'''


def build_skill_md(base_url: str, token: str = "") -> str:
    # Never print the real token into documentation; it is written to config.json.
    return SKILL_MD.replace("__BASE_URL__", base_url.rstrip("/")).replace(
        "__TOKEN__", token and "(见 config.json)" or ""
    )


def build_config(base_url: str, token: str = "", timeout: int = 1800) -> str:
    return json.dumps(
        {
            "base_url": base_url.rstrip("/"),
            "token": token or "",
            "timeout": timeout,
        },
        ensure_ascii=False,
        indent=2,
    ) + "\n"


def build_zip(base_url: str, token: str = "", timeout: int = 1800) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        root = SKILL_NAME
        archive.writestr(f"{root}/SKILL.md", build_skill_md(base_url, token))
        archive.writestr(f"{root}/config.example.json", build_config(base_url, "", timeout))
        archive.writestr(f"{root}/config.json", build_config(base_url, token, timeout))
        archive.writestr(f"{root}/scripts/asr_transcribe.py", SCRIPT)
        archive.writestr(
            f"{root}/README.md",
            "# whaleasr-transcribe\n\n"
            "WhaleASR 鲸听服务的 agent skill。解压后把整个目录放进 agent 的 "
            "skills 目录即可，无需安装依赖。\n",
        )
    return buffer.getvalue()


def preview(base_url: str = "http://127.0.0.1:12888", token: str = "") -> str:
    return build_skill_md(base_url, token)
