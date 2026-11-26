"""ffmpeg discovery / installation and audio probing & splitting helpers."""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
import wave
import zipfile
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple
from urllib.parse import urlparse

from config import (
    AUDIO_NATIVE,
    AUDIO_NEEDS_FFMPEG,
    PROJECT_ROOT,
    Settings,
    VIDEO_EXTS,
    effective_paths,
    get_settings,
    save_settings,
)


class MediaError(Exception):
    def __init__(self, status: int, code: str, message: str, hint: str = ""):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.hint = hint


# ------------------------------------------------------------------ process
def _no_window() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0


def run_cmd(cmd: List[str], timeout: int = 60, env: Optional[dict] = None) -> Tuple[int, str, str]:
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            creationflags=_no_window(),
            env=env,
        )
        return (
            proc.returncode,
            proc.stdout.decode("utf-8", "ignore"),
            proc.stderr.decode("utf-8", "ignore"),
        )
    except FileNotFoundError:
        return 127, "", f"not found: {cmd[0]}"
    except subprocess.TimeoutExpired:
        return 124, "", f"timeout after {timeout}s: {cmd[0]}"


# ------------------------------------------------------------- ffmpeg lookup
_ffmpeg_cache: Dict[str, object] = {"at": 0.0, "key": None, "value": None}
_CACHE_TTL = 8.0


def invalidate_ffmpeg_cache() -> None:
    _ffmpeg_cache["at"] = 0.0
    _ffmpeg_cache["key"] = None
    _ffmpeg_cache["value"] = None


def _common_ffmpeg_paths() -> Iterable[str]:
    if os.name == "nt":
        yield "C:/ffmpeg/bin/ffmpeg.exe"
        yield "C:/Program Files/ffmpeg/bin/ffmpeg.exe"
    else:
        yield "/usr/bin/ffmpeg"
        yield "/usr/local/bin/ffmpeg"
        yield "/opt/homebrew/bin/ffmpeg"
        yield "/snap/bin/ffmpeg"


def _bundled_ffmpeg() -> Iterable[str]:
    for pattern in ("ffmpeg*/bin/ffmpeg", "ffmpeg*/bin/ffmpeg.exe", "ffmpeg*"):
        for path in PROJECT_ROOT.glob(pattern):
            if path.is_file() and path.name.lower().startswith("ffmpeg"):
                yield str(path)


def _candidates(settings: Settings) -> List[Tuple[str, str]]:
    result: List[Tuple[str, str]] = []
    env_path = os.environ.get("FFMPEG_BIN")
    if env_path:
        result.append((env_path, "env:FFMPEG_BIN"))
    if settings.ffmpeg_path:
        result.append((settings.ffmpeg_path, "settings"))
    which = shutil.which("ffmpeg")
    if which:
        result.append((which, "PATH"))
    try:
        import imageio_ffmpeg  # type: ignore

        result.append((imageio_ffmpeg.get_ffmpeg_exe(), "pip:imageio-ffmpeg"))
    except Exception:
        pass
    for path in _bundled_ffmpeg():
        result.append((path, "bundled"))
    for path in _common_ffmpeg_paths():
        result.append((path, "system"))
    return result


def _ffprobe_for(ffmpeg_path: str, settings: Settings) -> Optional[Dict[str, object]]:
    candidates: List[str] = []
    if os.environ.get("FFPROBE_BIN"):
        candidates.append(os.environ["FFPROBE_BIN"])
    if settings.ffprobe_path:
        candidates.append(settings.ffprobe_path)
    ff = Path(ffmpeg_path)
    exe = "ffprobe.exe" if os.name == "nt" else "ffprobe"
    candidates.append(str(ff.with_name(exe)))
    for name in ("ffprobe", "ffprobe.exe"):
        found = shutil.which(name)
        if found:
            candidates.append(found)
    for path in ("/usr/bin/ffprobe", "/usr/local/bin/ffprobe", "C:/ffmpeg/bin/ffprobe.exe"):
        candidates.append(path)
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            rc, out, err = run_cmd([candidate, "-version"], 8)
            if rc == 0:
                version = (out or err).splitlines()[0].strip()
                return {"found": True, "path": str(Path(candidate)), "version": version}
    return None


def detect_ffmpeg(settings: Optional[Settings] = None, use_cache: bool = True) -> Dict[str, object]:
    settings = settings or get_settings()
    key = (settings.ffmpeg_path, os.environ.get("FFMPEG_BIN"), os.environ.get("PATH"))
    now = time.time()
    if (
        use_cache
        and _ffmpeg_cache["value"] is not None
        and _ffmpeg_cache["key"] == key
        and now - float(_ffmpeg_cache["at"]) < _CACHE_TTL
    ):
        return dict(_ffmpeg_cache["value"])  # type: ignore[arg-type]

    seen = set()
    for raw, source in _candidates(settings):
        if not raw:
            continue
        path = Path(raw).expanduser()
        try:
            resolved = str(path.resolve())
        except OSError:
            resolved = str(path)
        if resolved in seen:
            continue
        seen.add(resolved)
        if not path.is_file():
            continue
        rc, out, err = run_cmd([resolved, "-version"], 8)
        if rc != 0:
            continue
        version = (out or err).splitlines()[0].strip()
        value: Dict[str, object] = {
            "found": True,
            "path": resolved,
            "version": version,
            "source": source,
            "ffprobe": _ffprobe_for(resolved, settings),
            "impact": ffmpeg_impact(True),
        }
        _ffmpeg_cache.update({"at": now, "key": key, "value": value})
        return dict(value)

    value = {
        "found": False,
        "path": "",
        "version": "",
        "source": "",
        "ffprobe": None,
        "impact": ffmpeg_impact(False),
    }
    _ffmpeg_cache.update({"at": now, "key": key, "value": value})
    return dict(value)


def ffmpeg_impact(found: bool) -> Dict[str, object]:
    """Human-readable consequences, surfaced in the UI."""
    native = sorted(AUDIO_NATIVE)
    needs = sorted(AUDIO_NEEDS_FFMPEG)
    video = sorted(VIDEO_EXTS)
    if found:
        return {
            "level": "ok",
            "title": "ffmpeg 已就绪，全部格式可用",
            "works": native + needs + video,
            "unavailable": [],
            "notes": [
                "可把 m4a/aac/opus 等格式转为 16kHz 单声道 wav 再推理。",
                "可上传视频，自动提取音轨并转写或单独导出音频。",
                "可读取时长，超过阈值的音频会自动切分后逐段转写。",
            ],
        }
    return {
        "level": "warn",
        "title": "未检测到 ffmpeg，部分能力不可用",
        "works": native,
        "unavailable": needs + video + ["时长探测", "长音频自动切分（非 wav）"],
        "notes": [
            "wav / mp3 / flac 仍可直接转写（二进制内置解码器）。",
            "m4a / aac / opus / ogg / wma / amr 等格式会直接失败。",
            "视频（mp4 / mkv / mov …）无法上传，也无法提取音频。",
            "无法读取 mp3/flac 时长，超过阈值也不会切分，长音频更容易超时。",
            "如需这些能力，请在「环境检测」页一键安装，或手动指定 ffmpeg 路径。",
        ],
    }


# -------------------------------------------- root helper (run_dependence)
# The web backend may run as an unprivileged user.  A small Go service started
# by the container entrypoint as root listens on 127.0.0.1 and runs the fixed
# command `apt install ffmpeg -y`.  The browser's apt button reaches it through
# this backend, never directly.
_DEPENDENCE_CACHE: Dict[str, object] = {"at": 0.0, "value": None}
_DEPENDENCE_CACHE_TTL = 5.0


def _dependence_config() -> Tuple[str, str]:
    url = (os.environ.get("DEPENDENCE_URL") or "").strip().rstrip("/")
    token = (os.environ.get("DEPENDENCE_TOKEN") or "").strip()
    return url, token


def _dependence_health(timeout: float = 1.5, use_cache: bool = True) -> Optional[Dict[str, object]]:
    """Return the helper's /health payload, or None when it is not running."""
    url, token = _dependence_config()
    if not url:
        return None

    now = time.time()
    if use_cache and now - float(_DEPENDENCE_CACHE["at"] or 0.0) < _DEPENDENCE_CACHE_TTL:
        cached = _DEPENDENCE_CACHE["value"]
        return dict(cached) if isinstance(cached, dict) else None

    value: Optional[Dict[str, object]] = None
    try:
        headers = {"Accept": "application/json"}
        if token:
            headers["X-Dependence-Token"] = token
        req = urllib.request.Request(url + "/health", headers=headers, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8", "ignore"))
        if isinstance(payload, dict):
            value = payload
    except Exception:
        value = None

    _DEPENDENCE_CACHE["at"] = time.time()
    _DEPENDENCE_CACHE["value"] = value
    return value


def can_install() -> Dict[str, object]:
    is_linux = sys.platform.startswith("linux")
    has_apt = is_linux and bool(shutil.which("apt-get"))
    is_root = is_linux and hasattr(os, "geteuid") and os.geteuid() == 0
    helper = _dependence_health()
    helper_ok = bool(helper and helper.get("ok"))
    helper_root = bool(helper and helper.get("root"))

    # Prefer the root helper: the Python process itself usually runs as `asr`.
    apt = (helper_ok and helper_root) or (has_apt and is_root)
    apt_root = is_root or (helper_ok and helper_root)

    if is_root:
        hint = ""
    elif helper_ok and helper_root:
        hint = ""
    elif helper_ok:
        hint = "root 安装服务没有以 root 权限运行，请检查容器启动方式，或改用「下载静态版」"
    elif not is_linux:
        hint = "apt 仅支持 Debian/Ubuntu/fnOS 等 Linux 系统，请改用 pip 或「下载静态版」"
    else:
        hint = "apt 安装需要 root：请用「下载静态版」，或在终端用 root 手动安装 ffmpeg"

    return {
        "apt": apt,
        "apt_root": apt_root,
        "helper": helper_ok,
        "pip": True,
        "download": bool(static_ffmpeg_url()),
        "download_url": static_ffmpeg_url(),
        "manual": True,
        "platform": sys.platform,
        "hint": hint,
    }


# ------------------------------------------------ static ffmpeg (no apt/pip)
# 静态构建：单文件、自带全部编解码器，不依赖系统 libav*。
# Linux 默认用 johnvansickle 的 static 构建（amd64 约 42MB，含 ffmpeg/ffprobe），
# Windows 默认用 BtbN 的 win64 zip。
# 国内访问慢时，可用环境变量 FFMPEG_DOWNLOAD_URL 指向镜像直链（tar.xz/zip）。
_STATIC_FFMPEG_URLS = {
    ("linux", "x86_64"): "https://johnvansickle.com/ffmpeg/releases/ffmpeg-release-amd64-static.tar.xz",
    ("linux", "aarch64"): "https://johnvansickle.com/ffmpeg/releases/ffmpeg-release-arm64-static.tar.xz",
    ("win32", "x86_64"): "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip",
}

_STATIC_BINARIES = {"ffmpeg", "ffprobe", "ffmpeg.exe", "ffprobe.exe"}


def _platform_key() -> Tuple[str, str]:
    machine = platform.machine().lower()
    if machine in ("amd64", "x64"):
        machine = "x86_64"
    elif machine in ("arm64", "armv8", "aarch64"):
        machine = "aarch64"
    if os.name == "nt":
        return "win32", machine
    return sys.platform.split("-")[0], machine


def static_ffmpeg_url() -> str:
    """Download URL for a self-contained ffmpeg build, or "" when unknown."""
    override = (os.environ.get("FFMPEG_DOWNLOAD_URL") or "").strip()
    if override:
        return override
    return _STATIC_FFMPEG_URLS.get(_platform_key(), "")


def _download_file(url: str, dest: Path, log: List[str]) -> int:
    request = urllib.request.Request(url, headers={"User-Agent": "whaleasr-ffmpeg-installer"})
    total = 0
    done = 0
    last_mark = -1
    try:
        with urllib.request.urlopen(request, timeout=60) as response, open(dest, "wb") as handle:
            total = int(response.headers.get("Content-Length") or 0)
            while True:
                chunk = response.read(256 * 1024)
                if not chunk:
                    break
                handle.write(chunk)
                done += len(chunk)
                if done > 2 * 1024 * 1024 * 1024:
                    raise MediaError(400, "download_too_large", "下载文件超过 2GB，已中止")
                mark = done // (10 * 1024 * 1024)
                if mark != last_mark:
                    last_mark = mark
                    if total:
                        log.append(f"已下载 {done / 1048576:.0f} MB / {total / 1048576:.0f} MB")
                    else:
                        log.append(f"已下载 {done / 1048576:.0f} MB")
    except MediaError:
        raise
    except Exception as exc:  # noqa: BLE001 - urllib raises many error types
        raise MediaError(
            502,
            "download_failed",
            f"下载 ffmpeg 失败：{type(exc).__name__}: {exc}",
            "可设置环境变量 FFMPEG_DOWNLOAD_URL 指向国内镜像（需直链 tar.xz/zip），"
            "或手动把静态 ffmpeg 放到数据目录的 bin/ 下。",
        )
    if done == 0:
        raise MediaError(502, "download_empty", "下载到的文件为空", "请检查下载地址是否可用。")
    return done


def _extract_ffmpeg_binaries(archive: Path, target: Path) -> List[Path]:
    """Extract only ffmpeg/ffprobe from a tar.xz / tar.gz / zip archive."""
    target.mkdir(parents=True, exist_ok=True)
    written: List[Path] = []

    def save(name: str, source) -> None:
        base = Path(name).name
        if base.lower() not in _STATIC_BINARIES:
            return
        out = target / base
        with open(out, "wb") as dst:
            shutil.copyfileobj(source, dst)
        if os.name != "nt":
            os.chmod(out, 0o755)
        written.append(out)

    if archive.suffix.lower() == ".zip":
        with zipfile.ZipFile(archive) as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                with zf.open(info) as src:
                    save(info.filename, src)
    else:
        with tarfile.open(archive, "r:*") as tf:
            for member in tf.getmembers():
                if not member.isfile():
                    continue
                if Path(member.name).name.lower() not in _STATIC_BINARIES:
                    continue
                src = tf.extractfile(member)
                if src is None:
                    continue
                with src:
                    save(member.name, src)
    return written


def install_static_ffmpeg(url: str = "", timeout: int = 1800) -> Dict[str, object]:
    """Download a static ffmpeg build into <data_dir>/bin (no root, no pip)."""
    started = time.time()
    log: List[str] = []
    url = (url or "").strip() or static_ffmpeg_url()
    if not url:
        raise MediaError(
            400,
            "no_download_url",
            "当前平台没有内置的静态 ffmpeg 下载地址",
            "可设置环境变量 FFMPEG_DOWNLOAD_URL（tar.xz/zip 直链），或手动指定 ffmpeg 路径。",
        )
    if not url.lower().startswith(("http://", "https://")):
        raise MediaError(400, "bad_url", "下载地址必须是 http:// 或 https:// 直链")

    data_dir = Path(effective_paths(get_settings())["data_dir"])
    target = data_dir / "bin"
    tmp_dir = data_dir / ".tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    is_zip = urlparse(url).path.lower().endswith(".zip")
    archive = tmp_dir / ("ffmpeg-download.zip" if is_zip else "ffmpeg-download.tar.xz")

    log.append(f"下载地址：{url}")
    log.append(f"安装目录：{target}")
    try:
        size = _download_file(url, archive, log)
        log.append(f"下载完成：{size / 1048576:.1f} MB")
        written = _extract_ffmpeg_binaries(archive, target)
    finally:
        try:
            archive.unlink()
        except OSError:
            pass

    if not written:
        raise MediaError(
            500,
            "archive_no_binary",
            "压缩包里没有找到 ffmpeg / ffprobe",
            "请确认下载的是静态构建（BtbN / johnvansickle 等）。",
        )
    log.append("已解压：" + "、".join(str(p) for p in written))

    exe = target / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")
    rc, out, err = run_cmd([str(exe), "-version"], 15)
    if rc != 0:
        raise MediaError(
            500,
            "ffmpeg_invalid",
            "下载的 ffmpeg 无法运行",
            (err or out or "")[-500:] or "可能是架构不匹配或文件损坏，请换一个下载地址。",
        )
    log.append("版本：" + (out or err).splitlines()[0].strip())

    patch: Dict[str, str] = {"ffmpeg_path": str(exe)}
    probe = target / ("ffprobe.exe" if os.name == "nt" else "ffprobe")
    if probe.is_file():
        patch["ffprobe_path"] = str(probe)
        log.append("已解压 ffprobe：" + str(probe))
    save_settings(patch)
    invalidate_ffmpeg_cache()
    info = detect_ffmpeg(use_cache=False)
    log.append("已写入设置，当前检测路径：" + str(info.get("path") or exe))
    return {
        "ok": bool(info.get("found")),
        "method": "download",
        "elapsed_sec": round(time.time() - started, 1),
        "log": "\n".join(log)[-12000:],
        "ffmpeg": info,
    }


def _install_ffmpeg_via_dependence(timeout: int) -> Dict[str, object]:
    """Ask the loopback root helper to run `apt install ffmpeg -y`."""
    helper_url, token = _dependence_config()
    if not helper_url:
        raise MediaError(
            503,
            "dependence_not_configured",
            "未配置 root 安装服务（DEPENDENCE_URL）",
            "请用包含 run_dependence 的镜像启动，或改用「下载静态版」。",
        )

    started = time.time()
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if token:
        headers["X-Dependence-Token"] = token
    req = urllib.request.Request(
        helper_url + "/install_ffmpeg",
        data=b"{}",
        headers=headers,
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=max(60, timeout + 120)) as resp:
            payload = json.loads(resp.read().decode("utf-8", "ignore"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "ignore")
        message = f"root 安装服务返回 HTTP {exc.code}"
        hint = body[-1000:]
        try:
            parsed = json.loads(body)
            if isinstance(parsed, dict):
                message = str(parsed.get("error") or message)
                hint = str(parsed.get("hint") or hint)
        except Exception:
            pass
        raise MediaError(exc.code if exc.code >= 400 else 502, "dependence_failed", message, hint)
    except Exception as exc:
        raise MediaError(
            502,
            "dependence_unreachable",
            "无法连接 root 安装服务（run_dependence）",
            str(exc),
        )

    if not isinstance(payload, dict):
        raise MediaError(502, "dependence_bad_response", "root 安装服务返回了无效响应")

    log = str(payload.get("log") or "")
    if payload.get("error"):
        log = (log + "\n" + str(payload.get("error"))).strip()
    if payload.get("ffmpeg_path"):
        log += "\n\nffmpeg: " + str(payload.get("ffmpeg_path"))
        if payload.get("ffmpeg_version"):
            log += "\n" + str(payload.get("ffmpeg_version"))

    invalidate_ffmpeg_cache()
    info = detect_ffmpeg(use_cache=False)
    return {
        "ok": bool(payload.get("ok")),
        "method": "apt",
        "elapsed_sec": round(time.time() - started, 1),
        "log": log[-12000:],
        "ffmpeg": info,
    }


def install_ffmpeg(method: str, url: str = "", timeout: int = 1200) -> Dict[str, object]:
    """Install via apt / pip / static download (BtbN builds, no root needed)."""
    method = (method or "").lower()
    if method in ("download", "static", "static-download"):
        return install_static_ffmpeg(url, timeout=timeout)
    started = time.time()
    log = ""
    ok = False

    if method == "pip":
        cmd = [
            sys.executable, "-m", "pip", "install", "--upgrade",
            "--disable-pip-version-check", "imageio-ffmpeg",
        ]
        rc, out, err = run_cmd(cmd, timeout=timeout)
        log = (out + "\n" + err).strip()

        # uv-created virtualenvs often have no pip at all.
        if rc != 0 and "No module named pip" in log:
            uv = shutil.which("uv")
            if uv:
                uv_cmd = [uv, "pip", "install", "--python", sys.executable, "imageio-ffmpeg"]
                rc, out, err = run_cmd(uv_cmd, timeout=timeout)
                log += "\n\n[fallback] " + " ".join(uv_cmd) + "\n" + (out + "\n" + err).strip()
                cmd = uv_cmd

        if rc != 0 and "externally-managed-environment" in log:
            cmd = cmd + ["--break-system-packages"]
            rc, out, err = run_cmd(cmd, timeout=timeout)
            log = (out + "\n" + err).strip()
        ok = rc == 0
        if not ok:
            log += "\n\n提示：可手动执行 " + " ".join(cmd)
    elif method in ("apt", "apt-get"):
        # Preferred path: forward to the root helper over loopback.  The Go
        # service runs `apt install ffmpeg -y` and returns the captured log.
        helper = _dependence_health(use_cache=False)
        if helper and helper.get("ok"):
            return _install_ffmpeg_via_dependence(timeout)

        # Standalone fallback for a root-run backend (host deployments, tests).
        if not sys.platform.startswith("linux"):
            raise MediaError(400, "unsupported_platform", "apt 仅支持 Debian/Ubuntu/fnOS 等 Linux 系统")
        if not shutil.which("apt-get"):
            raise MediaError(400, "apt_missing", "当前系统没有 apt-get", "请改用「下载静态版」或 pip 安装 imageio-ffmpeg，或手动安装 ffmpeg。")
        if hasattr(os, "geteuid") and os.geteuid() != 0:
            raise MediaError(
                403,
                "not_root",
                "当前进程不是 root，也没有可用的 root 安装服务",
                "请用包含 run_dependence 的镜像启动，或改用「下载静态版」（无需 root）。",
            )
        env = dict(os.environ)
        env["DEBIAN_FRONTEND"] = "noninteractive"
        rc1, out1, err1 = run_cmd(["apt-get", "update"], timeout=timeout, env=env)
        rc2, out2, err2 = run_cmd(
            ["apt", "install", "ffmpeg", "-y"],
            timeout=timeout,
            env=env,
        )
        log = (out1 + "\n" + err1 + "\n" + out2 + "\n" + err2).strip()
        ok = rc2 == 0
        if not ok:
            log += "\n\n提示：请确认系统源可用，或换用 pip 方式安装 imageio-ffmpeg。"
    else:
        raise MediaError(400, "unknown_method", f"不支持的安装方式：{method}")

    invalidate_ffmpeg_cache()
    info = detect_ffmpeg(use_cache=False)
    if len(log) > 12000:
        log = log[-12000:]
    return {
        "ok": ok,
        "method": method,
        "elapsed_sec": round(time.time() - started, 1),
        "log": log,
        "ffmpeg": info,
    }


def set_ffmpeg_path(path: str) -> Dict[str, object]:
    path = (path or "").strip()
    if path:
        candidate = Path(path).expanduser()
        if not candidate.is_file():
            raise MediaError(400, "not_found", f"文件不存在：{path}")
        rc, out, err = run_cmd([str(candidate), "-version"], 10)
        if rc != 0:
            raise MediaError(400, "invalid_ffmpeg", f"无法执行该文件：{path}", (err or out)[-500:])
    invalidate_ffmpeg_cache()
    return detect_ffmpeg(use_cache=False)


# ------------------------------------------------------------------ duration
def probe_duration(path: Path, ffmpeg_info: Optional[Dict[str, object]] = None) -> Optional[float]:
    suffix = path.suffix.lower()
    if suffix in (".wav", ".wave"):
        try:
            with wave.open(str(path), "rb") as wav:
                rate = wav.getframerate()
                if rate:
                    return wav.getnframes() / float(rate)
        except (wave.Error, OSError):
            pass

    ffmpeg_info = ffmpeg_info or detect_ffmpeg()
    probe = ffmpeg_info.get("ffprobe") if ffmpeg_info else None
    if isinstance(probe, dict) and probe.get("found"):
        rc, out, err = run_cmd(
            [
                str(probe["path"]), "-v", "error", "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1", str(path),
            ],
            60,
        )
        if rc == 0:
            try:
                value = float(out.strip().splitlines()[0])
                if value > 0:
                    return value
            except (ValueError, IndexError):
                pass

    if ffmpeg_info and ffmpeg_info.get("found"):
        rc, out, err = run_cmd(
            [str(ffmpeg_info["path"]), "-nostdin", "-hide_banner", "-i", str(path)],
            60,
        )
        match = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", err)
        if match:
            hours, minutes, seconds = match.groups()
            return int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    return None


# --------------------------------------------------------------- conversion
def convert_to_wav(src: Path, dst: Path, ffmpeg_info: Optional[Dict[str, object]] = None,
                   timeout: int = 3600) -> None:
    ffmpeg_info = ffmpeg_info or detect_ffmpeg()
    if not ffmpeg_info.get("found"):
        raise MediaError(
            415,
            "ffmpeg_required",
            "该格式需要 ffmpeg 才能处理",
            "请到「环境检测」页安装 ffmpeg，或把 m4a/aac/opus/视频先转成 wav/mp3/flac。",
        )
    dst.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        str(ffmpeg_info["path"]), "-y", "-nostdin", "-hide_banner", "-loglevel", "error",
        "-i", str(src), "-vn", "-ac", "1", "-ar", "16000",
        "-acodec", "pcm_s16le", "-f", "wav", str(dst),
    ]
    rc, out, err = run_cmd(cmd, timeout=timeout)
    if rc != 0:
        detail = (err or out).strip()[-1200:]
        raise MediaError(
            422,
            "ffmpeg_failed",
            f"解码失败：{src.name}",
            "文件可能损坏、编码不受支持，或扩展名与实际内容不符。\n" + detail,
        )


def is_wav_16k_mono(path: Path) -> bool:
    try:
        with wave.open(str(path), "rb") as wav:
            return (
                wav.getframerate() == 16000
                and wav.getnchannels() == 1
                and wav.getsampwidth() == 2
            )
    except (wave.Error, OSError):
        return False


def split_wav(path: Path, chunk_seconds: int, out_dir: Path, prefix: str = "chunk") -> List[Dict[str, object]]:
    """Split a PCM wav into exact chunks.  Returns [{index,start,path,duration}]."""
    out_dir.mkdir(parents=True, exist_ok=True)
    chunks: List[Dict[str, object]] = []
    with wave.open(str(path), "rb") as wav:
        rate = wav.getframerate()
        channels = wav.getnchannels()
        width = wav.getsampwidth()
        if rate <= 0:
            return chunks
        frames_per_chunk = max(1, int(rate * chunk_seconds))
        total_frames = wav.getnframes()
        index = 0
        position = 0
        while position < total_frames:
            wav.setpos(position)
            frames = wav.readframes(min(frames_per_chunk, total_frames - position))
            if not frames:
                break
            target = out_dir / f"{prefix}.part{index:03d}.wav"
            with wave.open(str(target), "wb") as out:
                out.setnchannels(channels)
                out.setsampwidth(width)
                out.setframerate(rate)
                out.writeframes(frames)
            count = len(frames) // max(1, channels * width)
            duration = count / float(rate)
            chunks.append(
                {
                    "index": index,
                    "start": position / float(rate),
                    "duration": duration,
                    "path": target,
                }
            )
            position += count
            index += 1
    return chunks


# -------------------------------------------------------------------- srt io
_TS_RE = re.compile(r"(\d{1,3}):(\d{2}):(\d{2})[,.](\d{3})")


def _ts_to_seconds(value: str) -> float:
    match = _TS_RE.search(value)
    if not match:
        return 0.0
    hours, minutes, seconds, millis = match.groups()
    return int(hours) * 3600 + int(minutes) * 60 + int(seconds) + int(millis) / 1000.0


def format_ts(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    millis = int(round(seconds * 1000))
    hours, millis = divmod(millis, 3_600_000)
    minutes, millis = divmod(millis, 60_000)
    secs, millis = divmod(millis, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


# SenseVoice rich-text tags: <|zh|><|HAPPY|><|BGM|><|withitn|>text
_RICH_TAG_RE = re.compile(r"<\|([^|]+)\|>")
_RICH_LANGS = {"zh", "en", "yue", "ja", "ko", "nospeech"}
_RICH_EMOTIONS = {
    "HAPPY", "SAD", "ANGRY", "NEUTRAL", "EMO_UNKNOWN",
    "FEARFUL", "DISGUSTED", "SURPRISED",
}
_RICH_ITN = {"withitn", "woitn"}
_RICH_FIELDS = ("lang", "emotion", "event", "itn", "tags")


def split_rich_tags(text: str) -> Tuple[str, Dict[str, object]]:
    """Strip leading ``<|...|>`` SenseVoice tags and classify them.

    Returns the clean text plus optional ``lang``/``emotion``/``event``/``itn``
    and the raw ``tags`` list.  Plain text (no tags) is returned unchanged with
    an empty metadata dict.
    """
    raw = str(text or "")
    tags: List[str] = []
    pos = 0
    while True:
        match = _RICH_TAG_RE.match(raw, pos)
        if not match:
            break
        tags.append(match.group(1))
        pos = match.end()
    if not tags:
        return raw, {}

    clean = raw[pos:].lstrip()
    meta: Dict[str, object] = {"tags": tags}
    for tag in tags:
        low = tag.lower()
        if low in _RICH_LANGS and "lang" not in meta:
            meta["lang"] = low
        elif tag.upper() in _RICH_EMOTIONS and "emotion" not in meta:
            meta["emotion"] = tag.upper()
        elif low in _RICH_ITN and "itn" not in meta:
            meta["itn"] = low
        elif "event" not in meta:
            meta["event"] = tag
    return clean, meta


def parse_srt(text: str) -> List[Dict[str, object]]:
    segments: List[Dict[str, object]] = []
    blocks = re.split(r"\r?\n\s*\r?\n", (text or "").strip())
    for block in blocks:
        lines = [line for line in block.splitlines() if line.strip()]
        if len(lines) < 2:
            continue
        time_line = next((line for line in lines if "-->" in line), None)
        if not time_line:
            continue
        left, _, right = time_line.partition("-->")
        start = _ts_to_seconds(left)
        end = _ts_to_seconds(right)
        body_start = lines.index(time_line) + 1
        body = "\n".join(lines[body_start:]).strip()
        if not body:
            continue
        clean, meta = split_rich_tags(body)
        segment: Dict[str, object] = {"start": start, "end": end, "text": clean}
        segment.update(meta)
        segments.append(segment)
    return segments


def build_srt(segments: List[Dict[str, object]]) -> str:
    lines: List[str] = []
    for index, segment in enumerate(segments, 1):
        lines.append(str(index))
        lines.append(f"{format_ts(float(segment['start']))} --> {format_ts(float(segment['end']))}")
        lines.append(str(segment.get("text", "")).strip())
        lines.append("")
    return "\n".join(lines).strip() + ("\n" if lines else "")


def offset_segments(segments: List[Dict[str, object]], offset: float) -> List[Dict[str, object]]:
    shifted: List[Dict[str, object]] = []
    for segment in segments:
        item = dict(segment)
        item["start"] = float(segment["start"]) + offset
        item["end"] = float(segment["end"]) + offset
        shifted.append(item)
    return shifted


def normalize_segments(segments: List[Dict[str, object]]) -> List[Dict[str, object]]:
    normalized: List[Dict[str, object]] = []
    for index, segment in enumerate(segments, 1):
        item: Dict[str, object] = {
            "index": index,
            "start": format_ts(float(segment["start"])),
            "end": format_ts(float(segment["end"])),
            "text": str(segment.get("text", "")).strip(),
        }
        for field in _RICH_FIELDS:
            if segment.get(field) is not None:
                item[field] = segment[field]
        normalized.append(item)
    return normalized


def supported_summary() -> Dict[str, object]:
    return {
        "native": sorted(AUDIO_NATIVE),
        "needs_ffmpeg": sorted(AUDIO_NEEDS_FFMPEG),
        "video": sorted(VIDEO_EXTS),
        "outputs": [".srt", ".txt", ".json"],
    }


def make_work_dir(data_dir: str, task_id: str) -> Path:
    root = Path(data_dir) / ".work"
    root.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=f"{task_id}-", dir=str(root)))
