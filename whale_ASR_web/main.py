"""WhaleASR 鲸听: upload, auto-split, transcribe, storage, skill export & Dify API."""

from __future__ import annotations

import asyncio
import argparse
import getpass
import hmac
import json
import mimetypes
import os
import re
import secrets
import shutil
import string
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import (
    Depends, FastAPI, File, Form, Header, Query, Request, UploadFile,
    WebSocket, WebSocketDisconnect,
)
from fastapi.openapi.docs import get_redoc_html, get_swagger_ui_html
from fastapi.responses import (
    FileResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
    Response,
)
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict

import db as store
import skillgen
import storage_mgr
import streaming
import sysinfo
import updater
from config import (
    ALL_UPLOAD_EXTS,
    PROJECT_ROOT,
    Settings,
    classify_ext,
    effective_paths,
    get_settings,
    public_settings,
    save_settings,
)
from media import (
    MediaError,
    build_srt,
    convert_to_wav,
    detect_ffmpeg,
    format_ts,
    is_wav_16k_mono,
    make_work_dir,
    normalize_segments,
    offset_segments,
    parse_srt,
    probe_duration,
    set_ffmpeg_path,
    split_wav,
    supported_summary,
    install_ffmpeg,
    can_install,
)

STATIC_DIR = PROJECT_ROOT / "static"
MAX_SEGMENTS_IN_PAYLOAD = 5000

# Release archives published by scripts/make_release.py are served from here so
# every instance can be its own update source (or point UPDATE_BASE_URL at a
# central one).
RELEASES_DIR = Path(
    os.environ.get("RELEASES_DIR") or (Path(effective_paths()["data_dir"]) / "releases")
).expanduser()
try:
    RELEASES_DIR.mkdir(parents=True, exist_ok=True)
except OSError:
    pass


# ============================================================ errors
class AppError(Exception):
    def __init__(self, status: int, code: str, message: str, hint: str = ""):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.hint = hint


# ============================================================ auth
SESSION_COOKIE = "whaleasr_session"
MAX_LOGIN_ATTEMPTS = 8
_LOGIN_FAILS: Dict[str, List[float]] = {}


def _is_loopback_host(host: str) -> bool:
    return host in ("127.0.0.1", "::1", "localhost")


# Only trust X-Forwarded-For from an explicit proxy list or a local proxy.
# Otherwise any client could spoof the header and bypass login rate limiting.
_TRUSTED_PROXIES = {
    item.strip()
    for item in os.environ.get("TRUSTED_PROXIES", "").split(",")
    if item.strip()
}


def _client_ip(request: Request) -> str:
    peer = request.client.host if request.client else "unknown"
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded and (peer in _TRUSTED_PROXIES or _is_loopback_host(peer)):
        return forwarded.split(",")[0].strip()
    return peer


def _rate_limited(ip: str) -> bool:
    now = time.time()
    recent = [stamp for stamp in _LOGIN_FAILS.get(ip, []) if now - stamp < 300]
    _LOGIN_FAILS[ip] = recent
    return len(recent) >= MAX_LOGIN_ATTEMPTS


def _record_login_failure(ip: str) -> None:
    _LOGIN_FAILS.setdefault(ip, []).append(time.time())


def _clear_login_failures(ip: str) -> None:
    _LOGIN_FAILS.pop(ip, None)


def _supplied_token(x_admin_token: Optional[str], authorization: Optional[str]) -> str:
    supplied = (x_admin_token or "").strip()
    if not supplied and authorization:
        scheme, _, value = authorization.partition(" ")
        if scheme.lower() == "bearer":
            supplied = value.strip()
    return supplied


def _resolve_auth(
    request: Request,
    x_admin_token: Optional[str] = None,
    authorization: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Return the authenticated principal, or ``None``."""
    settings = get_settings()
    if not settings.auth_enabled:
        return {"kind": "disabled", "username": "", "must_change": False}

    session_token = request.cookies.get(SESSION_COOKIE)
    user = store.verify_session(session_token)
    if user:
        return {
            "kind": "session",
            "username": user.get("username", ""),
            "must_change": bool(user.get("must_change")),
            "user": user,
        }

    supplied = _supplied_token(x_admin_token, authorization)
    if supplied:
        legacy_ok = False
        if settings.admin_token:
            try:
                legacy_ok = hmac.compare_digest(supplied, settings.admin_token)
            except TypeError:
                legacy_ok = supplied == settings.admin_token
        if legacy_ok:
            return {"kind": "legacy_token", "username": "admin", "must_change": False}
        row = store.find_api_token(supplied)
        if row:
            return {"kind": "api_token", "username": "admin", "must_change": False, "token": row}
    return None


async def require_login(
    request: Request,
    x_admin_token: Optional[str] = Header(None, alias="X-Admin-Token"),
    authorization: Optional[str] = Header(None),
) -> None:
    """Allow a logged-in browser session or an API token."""
    auth = _resolve_auth(request, x_admin_token, authorization)
    if auth is None:
        if not store.has_user():
            raise AppError(
                401,
                "setup_required",
                "尚未初始化管理员账户",
                "请打开网页完成首次初始化，或运行 python main.py --set-password。",
            )
        raise AppError(
            401,
            "unauthorized",
            "请先登录",
            "请在网页登录，或在请求头携带有效的 API 令牌（Authorization: Bearer <token>）。",
        )


async def require_admin(
    request: Request,
    x_admin_token: Optional[str] = Header(None, alias="X-Admin-Token"),
    authorization: Optional[str] = Header(None),
) -> None:
    await require_login(request, x_admin_token, authorization)
    auth = _resolve_auth(request, x_admin_token, authorization)
    if auth and auth.get("kind") == "session" and auth.get("must_change"):
        raise AppError(
            403,
            "password_change_required",
            "首次登录必须修改密码",
            "请先在登录页把临时密码改成强密码，然后重新操作。",
        )


async def require_session(
    request: Request,
    x_admin_token: Optional[str] = Header(None, alias="X-Admin-Token"),
    authorization: Optional[str] = Header(None),
) -> None:
    """Sensitive settings/token/account operations must come from the browser.

    A leaked agent/Dify API token should not be able to mint more tokens, change
    the admin password, disable auth, install software, or delete server files.
    """
    await require_admin(request, x_admin_token, authorization)
    auth = _resolve_auth(request, x_admin_token, authorization)
    if auth and auth.get("kind") in ("api_token", "legacy_token"):
        raise AppError(
            403,
            "session_required",
            "该操作只允许浏览器登录会话",
            "API 令牌不能管理令牌、账户、设置或删除文件；请登录网页后操作。",
        )


def _set_session_cookie(response: Response, raw: str, request: Request) -> None:
    secure = (
        request.url.scheme == "https"
        or request.headers.get("x-forwarded-proto", "").lower() == "https"
    )
    response.set_cookie(
        SESSION_COOKIE,
        raw,
        max_age=store.SESSION_TTL_SEC,
        httponly=True,
        samesite="lax",
        secure=secure,
        path="/",
    )


def _clear_session_cookie(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/")


def _is_loopback(request: Request) -> bool:
    """True for the container/loopback health check (127.0.0.1 / ::1)."""
    host = request.client.host if request.client else ""
    return host in ("127.0.0.1", "::1", "localhost")


def _mask_token(raw: str) -> str:
    value = str(raw or "")
    if not value:
        return ""
    if len(value) <= 6:
        return "…"
    if len(value) <= 16:
        return value[:4] + "…" + value[-2:]
    return value[:10] + "…" + value[-6:]


def _public_token(row: Dict[str, Any]) -> Dict[str, Any]:
    """Never return the raw token after creation; list only a masked preview."""
    data = {
        key: row.get(key)
        for key in (
            "id", "name", "note", "created_at", "last_used_at",
            "revoked_at", "expires_at", "active",
        )
    }
    data["token_masked"] = _mask_token(str(row.get("token") or ""))
    return data


# ============================================================ files
_UNSAFE_NAME_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def sanitize_filename(filename: Optional[str], default: str = "audio.wav") -> str:
    raw = (filename or "").replace("\\", "/")
    name = raw.split("/")[-1]
    name = _UNSAFE_NAME_CHARS.sub("_", name).strip().strip(".")
    if not name or name in (".", ".."):
        return default
    return name


def ensure_within(base: Path, target: Path) -> Path:
    base_res = base.resolve()
    target_res = target.resolve()
    if target_res != base_res and not target_res.is_relative_to(base_res):
        raise AppError(400, "bad_path", "非法路径")
    return target_res


def unique_path(folder: Path, filename: str) -> Path:
    filename = sanitize_filename(filename)
    stem = Path(filename).stem
    suffix = Path(filename).suffix
    candidate = ensure_within(folder, folder / filename)
    if not candidate.exists():
        return candidate
    index = 1
    while True:
        candidate = ensure_within(folder, folder / f"{stem}_{index}{suffix}")
        if not candidate.exists():
            return candidate
        index += 1


def data_root() -> Path:
    root = Path(effective_paths()["data_dir"])
    root.mkdir(parents=True, exist_ok=True)
    return root


def day_dir() -> Path:
    root = data_root()
    day = root / datetime.now().strftime("%Y%m%d")
    day.mkdir(parents=True, exist_ok=True)
    return day


def _clean_stale_work(work_root: Path, older_than_sec: int = 86400) -> None:
    """Remove .work directories left behind by a crash/restart."""
    now = time.time()
    try:
        for child in work_root.iterdir():
            if not child.is_dir():
                continue
            try:
                if now - child.stat().st_mtime > older_than_sec:
                    shutil.rmtree(child, ignore_errors=True)
            except OSError:
                pass
    except OSError:
        pass


def _write_text(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


def _ascii_relpath(target: Path, base: Path) -> str:
    """Return an ASCII relative path when possible, else the absolute path."""
    try:
        relative = os.path.relpath(str(target), str(base))
    except ValueError:
        relative = str(target)
    if all(ord(char) < 128 for char in relative):
        return relative
    return str(target)


def _ascii_input_alias(path: Path, work_dir: Path) -> Path:
    """Give the binary an ASCII-only path.

    The llama.cpp audio loader uses fopen() with the local ANSI code page on
    Windows, so Chinese/emoji file names fail with "failed to open/decode".
    A hard link (or copy) into the work dir fixes that without duplicating data.
    """
    target = work_dir / ("infer_input" + path.suffix.lower())
    try:
        if target.resolve() == path.resolve():
            return path
    except OSError:
        pass
    try:
        target.unlink(missing_ok=True)
        os.link(path, target)
    except OSError:
        shutil.copyfile(path, target)
    return target


# ============================================================ task model
class TaskStopped(Exception):
    """Raised inside the pipeline when the user manually stops a task."""


TASKS: Dict[str, "TaskRecord"] = {}
task_queue: "asyncio.Queue[InferTask]" = asyncio.Queue()
_ACTIVE_PROCS: Dict[str, asyncio.subprocess.Process] = {}

stats: Dict[str, int] = {
    "received": 0,
    "completed": 0,
    "failed": 0,
    "stopped": 0,
    "in_queue": 0,
    "running": 0,
}


class InferTask(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)
    task_id: str


class TaskRecord(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    task_id: str
    original_filename: str
    saved_path: Path
    saved_dir: str
    size_bytes: int
    kind: str = "audio"
    output_mode: str = "text"
    rich_text: bool = False

    status: str = "queued"
    stage: str = "排队中"
    progress: int = 0

    created_at: float = 0.0
    started_at: Optional[float] = None
    finished_at: Optional[float] = None
    elapsed_sec: Optional[float] = None

    duration_sec: Optional[float] = None
    chunks_total: int = 0
    chunks_done: int = 0
    split_used: bool = False
    vad_segments: Optional[int] = None
    backend: str = "cpu"

    segments: List[dict] = []
    srt_text: str = ""
    text: str = ""
    srt_path: Optional[str] = None
    txt_path: Optional[str] = None
    json_path: Optional[str] = None
    audio_path: Optional[str] = None

    warnings: List[str] = []
    error: Optional[str] = None
    error_code: Optional[str] = None
    error_hint: Optional[str] = None

    ahead: int = 0
    behind: int = 0
    total_queue: int = 0
    worker_id: Optional[int] = None
    stop_requested: bool = False


def task_to_row(rec: TaskRecord) -> Dict[str, Any]:
    data = rec.model_dump()
    data["saved_path"] = str(rec.saved_path)
    data["split_used"] = bool(rec.split_used)
    data["stop_requested"] = bool(rec.stop_requested)
    data["updated_at"] = time.time()
    return data


def persist_task(rec: TaskRecord) -> None:
    try:
        store.save_task(task_to_row(rec))
    except Exception as exc:  # noqa: BLE001 - persistence must never break inference
        print(f"[whaleasr] 保存任务 {rec.task_id} 失败: {exc}")


def task_from_row(row: Dict[str, Any]) -> TaskRecord:
    allowed = set(TaskRecord.model_fields)
    data = {key: value for key, value in row.items() if key in allowed}
    data["saved_path"] = Path(str(data.get("saved_path") or ""))
    rec = TaskRecord(**data)
    rec.split_used = bool(rec.split_used)
    rec.stop_requested = bool(rec.stop_requested)
    rec.rich_text = bool(rec.rich_text)
    return rec


def get_task_record(task_id: str) -> Optional[TaskRecord]:
    rec = TASKS.get(task_id)
    if rec is not None:
        return rec
    row = store.get_task(task_id)
    if not row:
        return None
    rec = task_from_row(row)
    TASKS[task_id] = rec
    return rec


def prune_tasks() -> None:
    if len(TASKS) <= 800:
        return
    for task_id, rec in sorted(TASKS.items(), key=lambda item: item[1].created_at):
        if len(TASKS) <= 500:
            break
        if rec.status in ("done", "failed", "stopped"):
            TASKS.pop(task_id, None)


# ============================================================ inference
BACKEND_PRIORITY = ("cuda", "vulkan", "avx2", "cpu")
_FALLBACK_CODES = {"inference_failed", "illegal_instruction", "llama_missing"}
_BACKEND_COOLDOWN_SEC = 600
# After a GPU/AVX2 backend crashes, avoid paying the crash cost on every task.
_backend_cooldown: Dict[str, float] = {}


def resolve_backend(
    settings: Optional[Settings] = None,
    acceleration: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Pick CUDA -> Vulkan -> AVX2 -> CPU, only when hardware+binary exist."""
    settings = settings or get_settings()
    paths = effective_paths(settings)
    accel = acceleration or sysinfo.acceleration_info()
    nvidia = accel.get("nvidia", {})
    vulkan = accel.get("vulkan", {})
    cpu = accel.get("cpu", {}) or {}
    cpu_supports_avx2 = cpu.get("avx2") is True

    binaries = {
        "cpu": paths["llama_bin"],
        "avx2": paths["llama_bin_avx2"],
        "cuda": paths["llama_bin_cuda"],
        "vulkan": paths["llama_bin_vulkan"],
    }
    hardware = {
        "cpu": True,
        "avx2": cpu_supports_avx2,
        "cuda": bool(nvidia.get("available")),
        "vulkan": bool(vulkan.get("available")),
    }
    available = {
        backend: bool(hardware[backend] and Path(binaries[backend]).is_file())
        for backend in binaries
    }

    now = time.time()
    cooldowns = {
        backend: max(0, int(until - now))
        for backend, until in _backend_cooldown.items()
        if until > now
    }
    usable = {
        backend: bool(available[backend] and backend not in cooldowns)
        for backend in available
    }

    requested = (settings.inference_backend or "auto").strip().lower()
    warnings: List[str] = []

    if requested == "auto":
        selected = next((backend for backend in BACKEND_PRIORITY if usable[backend]), "cpu")
    elif requested in ("cpu", "avx2", "cuda", "vulkan"):
        selected = requested if usable[requested] else "cpu"
        if requested != "cpu" and selected == "cpu":
            reason = "临时禁用" if requested in cooldowns else "缺少硬件或二进制"
            warnings.append(f"请求的 {requested.upper()} 后端不可用（{reason}），已回退 CPU。")
            if requested == "avx2" and not cpu_supports_avx2:
                warnings.append("当前 CPU 未检测到 AVX2，不能使用 AVX2 二进制。")
    else:
        requested = "auto"
        selected = next((backend for backend in BACKEND_PRIORITY if usable[backend]), "cpu")

    if cooldowns and requested != "cpu":
        detail = "、".join(f"{name.upper()} 剩余 {sec}s" for name, sec in cooldowns.items())
        warnings.append(f"加速后端最近失败，已临时禁用（{detail}），避免每个任务重复崩溃。")

    if selected == "cpu":
        cpu_arch = str(cpu.get("arch", "")).lower()
        if cpu.get("avx2") is False and ("x86" in cpu_arch or "amd64" in cpu_arch):
            warnings.append("CPU 未检测到 AVX2，将使用通用 x64 版本，速度会更慢。")
        if not Path(binaries["cpu"]).is_file():
            warnings.append("CPU 推理二进制不存在，无法转写；请检查 LLAMA_BIN / 设置页路径。")
        if cpu_supports_avx2 and not Path(binaries["avx2"]).is_file():
            warnings.append("CPU 支持 AVX2，但未找到 AVX2 版二进制，已使用通用 CPU 版。")
        if hardware["cuda"] and not Path(binaries["cuda"]).is_file():
            warnings.append("检测到 NVIDIA GPU，但当前镜像/目录没有 CUDA 版二进制，已回退 CPU。")
        if hardware["vulkan"] and not Path(binaries["vulkan"]).is_file():
            warnings.append("检测到 Vulkan 设备，但当前镜像/目录没有 Vulkan 版二进制，已回退 CPU。")
        if not hardware["cuda"] and not hardware["vulkan"]:
            warnings.append("未检测到 CUDA / 硬件 Vulkan，使用 CPU 推理；长音频可能非常慢。")
    elif selected == "avx2":
        if not Path(binaries["avx2"]).is_file():
            warnings.append("AVX2 推理二进制不存在，无法转写；请检查 LLAMA_BIN_AVX2 / 设置页路径。")
    elif selected == "vulkan" and hardware["cuda"] and not Path(binaries["cuda"]).is_file():
        warnings.append("检测到 NVIDIA GPU，但未找到 CUDA 版二进制，改用 Vulkan。")

    return {
        "requested": requested,
        "backend": selected,
        "binary": binaries[selected],
        "binaries": binaries,
        "hardware": hardware,
        "available": available,
        "cooldowns": cooldowns,
        "cpu_avx2": cpu_supports_avx2,
        "warnings": warnings,
    }


def _is_stop_requested(task_id: Optional[str]) -> bool:
    if not task_id:
        return False
    rec = TASKS.get(task_id)
    return bool(rec and rec.stop_requested)


async def _run_binary(
    binary: str,
    backend: str,
    input_path: Path,
    timeout: int,
    task_id: Optional[str] = None,
    rich_text: bool = False,
) -> Dict[str, Any]:
    paths = effective_paths()
    llama = Path(binary)
    model = Path(paths["model_path"])
    vad = Path(paths["vad_path"])

    if not llama.is_file():
        raise AppError(
            500,
            "llama_missing",
            f"未找到 {backend.upper()} 推理二进制",
            f"当前路径：{llama}\n请在「设置」页填写正确路径，或设置 LLAMA_BIN / "
            f"LLAMA_BIN_{backend.upper()} 环境变量。",
        )
    if not model.is_file():
        raise AppError(
            500,
            "model_missing",
            "未找到 SenseVoice GGUF 模型",
            f"当前路径：{model}\n请下载 sensevoice-small-q8.gguf 并放到上述位置，或设置 MODEL_PATH。",
        )

    # Windows' C runtime cannot open non-ASCII absolute paths passed as argv.
    # Run from the model directory and use ASCII *relative* paths instead.
    cwd = model.parent
    cmd = [
        str(llama),
        "-m", _ascii_relpath(model, cwd),
        "-a", _ascii_relpath(input_path, cwd),
    ]
    if vad.is_file():
        cmd += ["--vad", _ascii_relpath(vad, cwd)]
    if backend in ("cuda", "vulkan"):
        cmd += ["--backend", backend]
    cmd += ["--srt"]
    if rich_text:
        cmd += ["--keep-tags"]

    started = time.perf_counter()
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        cwd=str(cwd),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    if task_id:
        _ACTIVE_PROCS[task_id] = proc
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        try:
            proc.kill()
            await proc.wait()
        except ProcessLookupError:
            pass
        if task_id and _is_stop_requested(task_id):
            raise TaskStopped()
        raise AppError(
            504,
            "inference_timeout",
            f"{backend.upper()} 单段推理超时（>{timeout}s）",
            "可调大「单段超时」，或减小「自动切分长度」；也可换更快的量化模型/后端。",
        )
    finally:
        if task_id:
            _ACTIVE_PROCS.pop(task_id, None)
    elapsed = time.perf_counter() - started

    out_text = stdout.decode("utf-8", "ignore")
    err_text = stderr.decode("utf-8", "ignore")
    if task_id and _is_stop_requested(task_id):
        raise TaskStopped()
    if proc.returncode != 0:
        # Windows 0xC000001D / Linux SIGILL: the AVX2 binary ran on a non-AVX2 CPU.
        if proc.returncode in (3221225501, -1073741795, 132, -4):
            raise AppError(
                500,
                "illegal_instruction",
                "推理进程因非法指令退出（CPU 可能不支持 AVX2）",
                "当前使用的大概率是 AVX2 版本二进制，但 CPU 未检测到 AVX2。"
                "请换用通用 x64 版本（funasr-llamacpp-*-x64 / *-cpu）并在「设置」里更新二进制路径。",
            )
        raise AppError(
            500,
            "inference_failed",
            f"{backend.upper()} 推理进程退出码 {proc.returncode}",
            err_text.strip()[-1500:] or "没有 stderr 输出，请确认模型、二进制与后端是否匹配。",
        )

    vad_segments = None
    match = re.search(r"(\d+)\s+vad segments", err_text)
    if match:
        vad_segments = int(match.group(1))

    return {
        "srt_text": out_text,
        "elapsed_sec": round(elapsed, 3),
        "vad_segments": vad_segments,
        "stderr": err_text.strip(),
        "backend": backend,
    }


async def run_sensevoice(
    input_path: Path,
    timeout: int,
    resolution: Optional[Dict[str, Any]] = None,
    warnings: Optional[List[str]] = None,
    task_id: Optional[str] = None,
    rich_text: bool = False,
) -> Dict[str, Any]:
    resolution = resolution or resolve_backend()
    try:
        return await _run_binary(
            str(resolution["binary"]), str(resolution["backend"]), input_path, timeout,
            task_id=task_id, rich_text=rich_text,
        )
    except AppError as exc:
        if _is_stop_requested(task_id):
            raise TaskStopped()
        if resolution["backend"] != "cpu" and exc.code in _FALLBACK_CODES:
            _backend_cooldown[str(resolution["backend"])] = time.time() + _BACKEND_COOLDOWN_SEC
            cpu_binary = resolution.get("binaries", {}).get("cpu")
            if cpu_binary and Path(str(cpu_binary)).is_file():
                if warnings is not None:
                    warnings.append(
                        f"{str(resolution['backend']).upper()} 后端失败，已自动回退 CPU：{exc.message}"
                    )
                result = await _run_binary(
                    str(cpu_binary), "cpu", input_path, timeout, task_id=task_id,
                    rich_text=rich_text,
                )
                result["fallback_from"] = resolution["backend"]
                return result
        raise


# ============================================================ pipeline
async def process_task(rec: TaskRecord) -> None:
    settings = get_settings()
    paths = effective_paths(settings)
    ffmpeg = detect_ffmpeg(settings)
    resolution = resolve_backend(settings)
    rec.backend = resolution["backend"]
    for warning in resolution["warnings"]:
        if warning not in rec.warnings:
            rec.warnings.append(warning)
    work_dir = make_work_dir(paths["data_dir"], rec.task_id)
    started = time.time()

    rec.status = "running"
    rec.started_at = started
    rec.stage = "准备"
    rec.error = None
    rec.error_code = None
    rec.error_hint = None
    persist_task(rec)

    try:
        if rec.stop_requested:
            raise TaskStopped()
        source = rec.saved_path
        if not source.is_file():
            raise AppError(404, "source_missing", "源文件不存在", "文件可能已被缓存清理，请重新上传。")
        kind = classify_ext(source.suffix)
        infer_input = source
        duration: Optional[float] = None

        if kind == "video":
            if not ffmpeg.get("found"):
                raise AppError(
                    415,
                    "ffmpeg_required",
                    "视频需要 ffmpeg 提取音轨",
                    "请到「环境检测」页安装 ffmpeg（apt 或 pip），或先把视频转成 wav/mp3/flac。",
                )
            rec.stage = "提取视频音轨"
            extracted = unique_path(source.parent, source.stem + ".audio.wav")
            await asyncio.to_thread(convert_to_wav, source, extracted, ffmpeg, 7200)
            rec.audio_path = str(extracted)
            infer_input = extracted
            duration = await asyncio.to_thread(probe_duration, extracted, ffmpeg)

            if rec.output_mode == "audio":
                rec.status = "done"
                rec.stage = "音频已提取"
                rec.progress = 100
                rec.finished_at = time.time()
                rec.elapsed_sec = round(time.time() - started, 3)
                rec.duration_sec = duration
                rec.text = ""
                persist_task(rec)
                return
        else:
            duration = await asyncio.to_thread(probe_duration, source, ffmpeg)
            if kind == "audio_ffmpeg":
                if not ffmpeg.get("found"):
                    raise AppError(
                        415,
                        "ffmpeg_required",
                        "该音频格式需要 ffmpeg 解码",
                        "请到「环境检测」页安装 ffmpeg，或先转成 wav/mp3/flac。",
                    )
                rec.stage = "转换为 16k wav"
                converted = work_dir / "input.wav"
                await asyncio.to_thread(convert_to_wav, source, converted, ffmpeg, 7200)
                infer_input = converted

        # The binary cannot open non-ASCII paths on Windows; always use an ASCII alias.
        try:
            same_dir = infer_input.parent.resolve() == work_dir.resolve()
        except OSError:
            same_dir = False
        if not same_dir:
            rec.stage = "准备输入"
            infer_input = await asyncio.to_thread(_ascii_input_alias, infer_input, work_dir)

        threshold = settings.autosplit_threshold_min * 60
        chunk_sec = settings.autosplit_chunk_min * 60

        # Long native audio: convert once so it can be split exactly.
        if (
            settings.autosplit_enabled
            and duration
            and duration > threshold
            and infer_input.suffix.lower() not in (".wav", ".wave")
        ):
            if ffmpeg.get("found"):
                rec.stage = "转换为 wav（切分准备）"
                converted = work_dir / "split_source.wav"
                await asyncio.to_thread(convert_to_wav, infer_input, converted, ffmpeg, 7200)
                infer_input = converted
            else:
                rec.warnings.append(
                    "缺少 ffmpeg，无法读取/切分该格式的时长，将整段转写；长音频可能超时。"
                )

        chunks: List[Dict[str, Any]] = []
        if (
            settings.autosplit_enabled
            and duration
            and duration > threshold
            and infer_input.suffix.lower() in (".wav", ".wave")
        ):
            rec.stage = "切分音频"
            chunks = await asyncio.to_thread(
                split_wav, infer_input, chunk_sec, work_dir, "chunk"
            )
            rec.split_used = len(chunks) > 1
            if rec.split_used:
                rec.warnings.append(
                    f"音频时长 {format_hms(duration)}，已自动切分为 {len(chunks)} 段"
                    f"（每段约 {settings.autosplit_chunk_min} 分钟）。"
                )

        if duration is None and not ffmpeg.get("found"):
            rec.warnings.append(
                "无法读取音频时长（缺少 ffmpeg），无法判断是否需要切分；长音频可能超时。"
            )

        if not chunks:
            chunks = [
                {
                    "index": 0,
                    "start": 0.0,
                    "duration": duration or 0.0,
                    "path": infer_input,
                }
            ]

        rec.chunks_total = len(chunks)
        rec.duration_sec = duration
        all_segments: List[dict] = []
        vad_total = 0
        total_elapsed = 0.0

        # Resume after a crash: reuse any chunk that already finished.  The
        # split is deterministic (fixed seconds), so index/start must match.
        completed_chunks = store.load_chunks(rec.task_id)
        if completed_chunks:
            reuse_note = f"已从断点恢复：复用 {len(completed_chunks)} 段已完成结果。"
            if reuse_note not in rec.warnings:
                rec.warnings.append(reuse_note)

        for chunk in chunks:
            if rec.stop_requested:
                raise TaskStopped()
            index = int(chunk["index"])
            start = float(chunk["start"])
            prior = completed_chunks.get(index)
            if prior and abs(float(prior.get("start", -1)) - start) < 0.5:
                all_segments.extend(prior.get("segments") or [])
                rec.chunks_done = index + 1
                rec.progress = int(rec.chunks_done / len(chunks) * 100)
                rec.stage = (
                    f"跳过已完成第 {index + 1}/{len(chunks)} 段"
                    if len(chunks) > 1
                    else "使用断点结果"
                )
                persist_task(rec)
                continue

            rec.stage = (
                f"转写第 {index + 1}/{len(chunks)} 段"
                if len(chunks) > 1
                else "转写中"
            )
            persist_task(rec)
            result = await run_sensevoice(
                Path(chunk["path"]),
                settings.infer_timeout_sec,
                resolution=resolution,
                warnings=rec.warnings,
                task_id=rec.task_id,
                rich_text=rec.rich_text,
            )
            rec.backend = str(result.get("backend", rec.backend))
            if result.get("fallback_from") and resolution["backend"] != "cpu":
                resolution = {
                    **resolution,
                    "requested": "cpu",
                    "backend": "cpu",
                    "binary": resolution["binaries"]["cpu"],
                }
            segments = parse_srt(result["srt_text"])
            offset = offset_segments(segments, start)
            all_segments.extend(offset)
            store.save_chunk(
                rec.task_id, index, start, float(chunk.get("duration") or 0.0), offset
            )
            if result.get("vad_segments"):
                vad_total += int(result["vad_segments"])
            total_elapsed += float(result["elapsed_sec"])
            rec.chunks_done = index + 1
            rec.progress = int(rec.chunks_done / len(chunks) * 100)
            persist_task(rec)

        if rec.stop_requested:
            raise TaskStopped()

        rec.stage = "写结果"
        persist_task(rec)
        full_srt = build_srt(all_segments)
        text = "\n".join(str(seg.get("text", "")).strip() for seg in all_segments).strip()
        segments = normalize_segments(all_segments)

        base = source.stem
        srt_path = source.parent / f"{base}.srt"
        if srt_path.exists():
            # a.mp3 and a.mp4 share the same stem; never overwrite another task
            srt_path = unique_path(source.parent, f"{base}.srt")
            base = srt_path.stem
        txt_path = source.parent / f"{base}.txt"
        json_path = source.parent / f"{base}.json"

        payload = {
            "task_id": rec.task_id,
            "source": rec.original_filename,
            "duration_sec": duration,
            "chunks": len(chunks),
            "split_used": rec.split_used,
            "rich_text": rec.rich_text,
            "text": text,
            "segments": segments,
            "srt": full_srt,
            "warnings": rec.warnings,
        }
        await asyncio.gather(
            asyncio.to_thread(_write_text, srt_path, full_srt),
            asyncio.to_thread(_write_text, txt_path, text),
            asyncio.to_thread(
                _write_text, json_path,
                json.dumps(payload, ensure_ascii=False, indent=2),
            ),
        )

        rec.srt_path = str(srt_path)
        rec.txt_path = str(txt_path)
        rec.json_path = str(json_path)
        rec.srt_text = full_srt
        rec.text = text
        rec.segments = segments[:MAX_SEGMENTS_IN_PAYLOAD]
        rec.vad_segments = vad_total or None
        rec.elapsed_sec = round(total_elapsed, 3)
        rec.progress = 100
        rec.stage = "完成"
        rec.status = "done"
        rec.finished_at = time.time()
        rec.stop_requested = False
        store.delete_chunks(rec.task_id)
        persist_task(rec)

    except TaskStopped:
        rec.status = "stopped"
        rec.stage = "已停止"
        rec.finished_at = time.time()
        rec.error = "任务已被手动停止"
        rec.error_code = "stopped"
        rec.error_hint = "手动停止的任务不会在服务重启后自动继续。"
        rec.elapsed_sec = round(time.time() - started, 3)
        store.delete_chunks(rec.task_id)
        persist_task(rec)
    except (AppError, MediaError) as exc:
        rec.status = "failed"
        rec.stage = "失败"
        rec.finished_at = time.time()
        rec.error = getattr(exc, "message", str(exc))
        rec.error_code = getattr(exc, "code", "error")
        rec.error_hint = getattr(exc, "hint", "")
        rec.elapsed_sec = round(time.time() - started, 3)
        persist_task(rec)
    except Exception as exc:  # noqa: BLE001 - surface unexpected failures to the UI
        rec.status = "failed"
        rec.stage = "失败"
        rec.finished_at = time.time()
        rec.error = f"{type(exc).__name__}: {exc}"
        rec.error_code = "internal_error"
        rec.error_hint = "请查看服务端日志，或把该文件转成 16k 单声道 wav 后重试。"
        rec.elapsed_sec = round(time.time() - started, 3)
        persist_task(rec)
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)
        rec.finished_at = rec.finished_at or time.time()
        if settings.max_storage_mb or settings.max_age_hours:
            try:
                await asyncio.to_thread(
                    storage_mgr.enforce,
                    data_root(),
                    settings.cleanup_keep_text,
                    settings.max_storage_mb * 1024 * 1024,
                    settings.max_age_hours,
                )
            except Exception:
                pass


async def worker(worker_id: int) -> None:
    while True:
        task = await task_queue.get()
        stats["in_queue"] = task_queue.qsize()
        stats["running"] += 1
        rec: Optional[TaskRecord] = None
        try:
            try:
                rec = TASKS.get(task.task_id) or get_task_record(task.task_id)
            except Exception as exc:  # noqa: BLE001 - a DB hiccup must not kill the worker
                print(
                    f"[whaleasr] worker{worker_id} 读取任务 {task.task_id} 失败：{type(exc).__name__}: {exc}",
                    flush=True,
                )
            if rec is not None:
                rec.worker_id = worker_id
            if rec is not None and rec.stop_requested:
                rec.status = "stopped"
                rec.stage = "已停止"
                rec.finished_at = rec.finished_at or time.time()
                store.delete_chunks(rec.task_id)
                persist_task(rec)
            elif rec is not None:
                await process_task(rec)
        except Exception as exc:  # noqa: BLE001 - never leave a task stuck in "queued"
            print(
                f"[whaleasr] worker{worker_id} 任务 {task.task_id} 异常：{type(exc).__name__}: {exc}",
                flush=True,
            )
            if rec is not None:
                rec.status = "failed"
                rec.stage = "失败"
                rec.error = f"{type(exc).__name__}: {exc}"
                rec.error_code = "internal_error"
                rec.error_hint = "请检查缓存目录权限和磁盘空间。"
                rec.finished_at = time.time()
                persist_task(rec)
        finally:
            if rec is not None:
                if rec.status == "done":
                    stats["completed"] += 1
                elif rec.status == "failed":
                    stats["failed"] += 1
                elif rec.status == "stopped":
                    stats["stopped"] += 1
            stats["running"] -= 1
            stats["in_queue"] = task_queue.qsize()
            task_queue.task_done()


_worker_tasks: Dict[int, "asyncio.Task[None]"] = {}
_background_tasks: "set[asyncio.Task[None]]" = set()
_workers_stopping = False


def _spawn_background(coro, name: str) -> "asyncio.Task[None]":
    """asyncio keeps only weak refs to tasks; hold a strong one or it may vanish."""
    task = asyncio.create_task(coro, name=name)
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return task


async def worker_supervisor() -> None:
    """Recreate workers that died unexpectedly, so the queue never stalls."""
    while not _workers_stopping:
        await asyncio.sleep(15)
        if _workers_stopping:
            return
        try:
            concurrency = get_settings().infer_concurrency
        except Exception:  # noqa: BLE001 - settings read must not kill the supervisor
            concurrency = 1
        for index in range(concurrency):
            current = _worker_tasks.get(index)
            if current is not None and not current.done():
                continue
            if current is not None and not current.cancelled():
                exc = current.exception()
                if exc is not None:
                    print(
                        f"[whaleasr] worker{index} 已退出：{type(exc).__name__}: {exc}",
                        flush=True,
                    )
            if _workers_stopping:
                return
            print(f"[whaleasr] 自动重启 worker{index}（队列不会丢任务）", flush=True)
            _worker_tasks[index] = _spawn_background(
                worker(index), f"whaleasr-worker-{index}"
            )


async def restore_pending_tasks() -> int:
    """Requeue tasks that were queued/running when the process died.

    Manually stopped tasks are intentionally not resumed.
    """
    rows = store.resumable_tasks()
    restored = 0
    for row in rows:
        rec = task_from_row(row)
        if rec.stop_requested:
            rec.status = "stopped"
            rec.stage = "已停止"
            rec.finished_at = rec.finished_at or time.time()
            rec.error = rec.error or "任务已被手动停止"
            rec.error_code = "stopped"
            rec.error_hint = "手动停止的任务不会在服务重启后自动继续。"
            store.delete_chunks(rec.task_id)
            persist_task(rec)
            continue
        if not rec.saved_path.is_file():
            rec.status = "failed"
            rec.stage = "失败"
            rec.error = "服务重启后找不到源文件，无法恢复任务"
            rec.error_code = "source_missing"
            rec.error_hint = "源文件可能已被缓存清理；请重新上传。"
            rec.finished_at = time.time()
            store.delete_chunks(rec.task_id)
            persist_task(rec)
            continue
        rec.status = "queued"
        rec.stage = "恢复排队（服务重启）"
        rec.progress = 0
        rec.stop_requested = False
        rec.started_at = None
        rec.finished_at = None
        rec.error = None
        rec.error_code = None
        rec.error_hint = None
        note = "服务重启后自动恢复该任务（已完成的片段会复用）。"
        if note not in rec.warnings:
            rec.warnings.append(note)
        TASKS[rec.task_id] = rec
        persist_task(rec)
        await task_queue.put(InferTask(task_id=rec.task_id))
        restored += 1
    if restored:
        stats["received"] += restored
        stats["in_queue"] = task_queue.qsize()
    return restored


async def cleanup_loop() -> None:
    while True:
        await asyncio.sleep(600)
        settings = get_settings()
        if settings.max_storage_mb or settings.max_age_hours:
            try:
                await asyncio.to_thread(
                    storage_mgr.enforce,
                    data_root(),
                    settings.cleanup_keep_text,
                    settings.max_storage_mb * 1024 * 1024,
                    settings.max_age_hours,
                )
            except Exception:
                pass


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    data_root()
    paths = effective_paths(settings)
    store.init()
    store.delete_expired_sessions()
    store.migrate_legacy_admin_token(settings.admin_token)
    work_root = Path(paths["data_dir"], ".work")
    work_root.mkdir(parents=True, exist_ok=True)
    _clean_stale_work(work_root)
    global _workers_stopping
    _workers_stopping = False
    for index in range(settings.infer_concurrency):
        _worker_tasks[index] = _spawn_background(
            worker(index), f"whaleasr-worker-{index}"
        )
    _spawn_background(worker_supervisor(), "whaleasr-worker-supervisor")
    _spawn_background(cleanup_loop(), "whaleasr-cleanup")
    restored = await restore_pending_tasks()
    print(
        f"[whaleasr] workers={settings.infer_concurrency} "
        f"data={paths['data_dir']} db={paths['db_path']} llama={paths['llama_bin']}"
        f" avx2={paths['llama_bin_avx2']}"
    )
    if not store.has_user():
        print(
            "[whaleasr] 首次启动：请打开网页完成管理员账户初始化，"
            "或运行: python main.py --set-password"
        )
    elif restored:
        print(f"[whaleasr] 已恢复 {restored} 个未完成转写任务")
    try:
        yield
    finally:
        _workers_stopping = True
        try:
            await asyncio.to_thread(streaming.get_server().stop)
        except Exception:  # noqa: BLE001 - shutdown must not fail
            pass


app = FastAPI(
    title="WhaleASR 鲸听 · 本地语音转写服务",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    lifespan=lifespan,
)


@app.middleware("http")
async def _secure_response(request: Request, call_next):
    """Security headers + never cache authenticated API responses."""
    response = await call_next(request)
    path = request.url.path
    if path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    elif path.startswith(("/api/", "/v1/", "/upload", "/task/", "/download/")) or path in (
        "/docs", "/redoc", "/openapi.json"
    ):
        response.headers["Cache-Control"] = "no-store"
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("X-Robots-Tag", "noindex, nofollow")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    if path == "/static/live" or path.startswith("/static/live/"):
        # Only the realtime page may request the microphone.
        response.headers.setdefault(
            "Permissions-Policy", "camera=(), microphone=(self), geolocation=()"
        )
    else:
        response.headers.setdefault(
            "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
        )
    if (
        request.url.scheme == "https"
        or request.headers.get("x-forwarded-proto", "").lower() == "https"
    ):
        response.headers.setdefault(
            "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
        )
    return response


@app.exception_handler(AppError)
async def _app_error_handler(_request: Request, exc: AppError):
    return JSONResponse(
        status_code=exc.status,
        content={
            "detail": {
                "code": exc.code,
                "message": exc.message,
                "hint": exc.hint,
            }
        },
    )


@app.exception_handler(MediaError)
async def _media_error_handler(_request: Request, exc: MediaError):
    return JSONResponse(
        status_code=exc.status,
        content={
            "detail": {
                "code": exc.code,
                "message": exc.message,
                "hint": exc.hint,
            }
        },
    )


# ============================================================ helpers
def format_hms(seconds: Optional[float]) -> str:
    if not seconds:
        return "-"
    seconds = int(seconds)
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


def _download_url(rec: TaskRecord, path: Optional[str]) -> Optional[str]:
    if not path:
        return None
    return f"/download/{rec.saved_dir}/{Path(path).name}"


def _task_audio_url(task_id: str) -> str:
    return f"/api/tasks/{task_id}/audio"


def build_result_payload(rec: TaskRecord) -> Dict[str, Any]:
    return {
        "task_id": rec.task_id,
        "status": rec.status,
        "stage": rec.stage,
        "progress": rec.progress,
        "audio_url": _task_audio_url(rec.task_id),
        "input": {
            "original_filename": rec.original_filename,
            "saved_path": str(rec.saved_path),
            "saved_dir": rec.saved_dir,
            "size_bytes": rec.size_bytes,
            "kind": rec.kind,
            "duration_sec": rec.duration_sec,
            "duration_hms": format_hms(rec.duration_sec),
            "output_mode": rec.output_mode,
        },
        "output": {
            "srt_path": rec.srt_path,
            "txt_path": rec.txt_path,
            "json_path": rec.json_path,
            "audio_path": rec.audio_path,
            "elapsed_sec": rec.elapsed_sec,
            "rich_text": rec.rich_text,
            "vad_segments": rec.vad_segments,
            "segments_count": len(rec.segments or []),
            "chunks_total": rec.chunks_total,
            "chunks_done": rec.chunks_done,
            "split_used": rec.split_used,
            "backend": rec.backend,
        },
        "download": {
            "audio": _download_url(rec, str(rec.saved_path)),
            "extracted_audio": _download_url(rec, rec.audio_path),
            "srt": _download_url(rec, rec.srt_path),
            "txt": _download_url(rec, rec.txt_path),
            "json": _download_url(rec, rec.json_path),
        },
        "segments": rec.segments or [],
        "text": rec.text,
        "srt_text": rec.srt_text,
        "warnings": rec.warnings,
        "error": rec.error,
        "error_code": rec.error_code,
        "error_hint": rec.error_hint,
        "stop_requested": rec.stop_requested,
        "stats": stats,
        "created_at": rec.created_at,
    }


def queue_payload(rec: TaskRecord) -> Dict[str, Any]:
    return {
        "ahead": rec.ahead,
        "behind": rec.behind,
        "total": rec.total_queue,
        "current_queue_size": task_queue.qsize(),
        "running": stats["running"],
        "concurrency": get_settings().infer_concurrency,
    }


# ============================================================ upload API
@app.post("/upload")
async def upload_and_transcribe(
    file: UploadFile = File(...),
    get: str = Query("status", description="status | down | text | json_srt | json_txt"),
    wait: bool = Query(False),
    output: str = Query("text", description="text | audio（audio 仅用于视频）"),
    rich_text: Optional[bool] = Form(None),
    _: None = Depends(require_admin),
):
    settings = get_settings()
    if rich_text is None:
        rich_text = bool(settings.rich_text_default)
    suffix = Path(file.filename or "").suffix.lower()
    kind = classify_ext(suffix)

    if kind == "unknown" or suffix not in ALL_UPLOAD_EXTS:
        raise AppError(
            415,
            "unsupported_format",
            f"不支持的文件格式：{suffix or '(无扩展名)'}",
            "支持音频：wav / mp3 / flac（原生），m4a / aac / opus / ogg / wma / amr（需 ffmpeg）；"
            "支持视频：mp4 / mkv / mov / avi / webm 等（需 ffmpeg）。"
            "可先转成 16kHz 单声道 wav 再上传。",
        )

    if output not in ("text", "audio"):
        raise AppError(400, "bad_output", "output 只能是 text 或 audio")
    if output == "audio" and kind != "video":
        raise AppError(400, "not_video", "仅视频支持「只提取音频」模式")
    if output == "audio":
        rich_text = False

    ffmpeg = detect_ffmpeg(settings)
    backend = resolve_backend(settings)
    if kind in ("video", "audio_ffmpeg") and not ffmpeg.get("found"):
        raise AppError(
            415,
            "ffmpeg_required",
            "该格式需要 ffmpeg，但当前未检测到",
            "请到「环境检测」页一键安装 ffmpeg（Debian/Ubuntu/fnOS 用 apt，由本机 root 安装服务执行；"
            "任意系统可用 pip 安装 imageio-ffmpeg），或在「设置」里指定 ffmpeg 路径。",
        )

    date_dir = day_dir()
    original_name = sanitize_filename(file.filename, f"{uuid.uuid4().hex}{suffix}")
    save_path = unique_path(date_dir, original_name)
    max_bytes = settings.max_upload_mb * 1024 * 1024
    total = 0
    try:
        with open(save_path, "wb") as handle:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise AppError(
                        413,
                        "file_too_large",
                        f"文件超过上限（{settings.max_upload_mb} MB）",
                        "可在「设置」页调大 max_upload_mb，或先截取/压缩文件。",
                    )
                await asyncio.to_thread(handle.write, chunk)
    except Exception:
        try:
            save_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise

    task_id = uuid.uuid4().hex
    rec = TaskRecord(
        task_id=task_id,
        original_filename=original_name,
        saved_path=save_path,
        saved_dir=date_dir.name,
        size_bytes=total,
        kind="video" if kind == "video" else "audio",
        output_mode=output,
        rich_text=bool(rich_text),
        backend=backend["backend"],
        warnings=list(backend["warnings"]),
        created_at=time.time(),
    )
    TASKS[task_id] = rec
    prune_tasks()
    stats["received"] += 1
    persist_task(rec)

    await task_queue.put(InferTask(task_id=task_id))
    qsize = task_queue.qsize()
    stats["in_queue"] = qsize
    rec.ahead = max(0, qsize - 1)
    rec.total_queue = qsize
    persist_task(rec)

    if wait or get in ("down", "text", "json_srt", "json_txt"):
        ok = await _wait_task_done(task_id)
        if not ok:
            rec_wait = TASKS.get(task_id)
            if rec_wait is not None and rec_wait.status == "stopped":
                raise AppError(409, "task_stopped", "任务已被手动停止", "请重新上传或从转写记录中重试。")
            raise AppError(
                500,
                TASKS[task_id].error_code or "task_failed",
                TASKS[task_id].error or "推理失败",
                TASKS[task_id].error_hint or "",
            )

    rec = TASKS[task_id]

    if get != "status" and rec.status in ("queued", "running"):
        get = "status"

    if get == "down":
        if not rec.srt_path:
            raise AppError(404, "no_srt", "该任务没有 SRT 输出")
        return FileResponse(
            rec.srt_path,
            media_type="application/x-subrip",
            filename=Path(rec.srt_path).name,
        )
    if get == "text":
        return PlainTextResponse(rec.text or "", media_type="text/plain; charset=utf-8")
    if get == "json_srt":
        return {
            "task_id": rec.task_id,
            "status": rec.status,
            "srt_text": rec.srt_text,
            "download": {"srt": _download_url(rec, rec.srt_path)},
            "output": build_result_payload(rec)["output"],
        }
    if get == "json_txt":
        return {**build_result_payload(rec), "srt_text": rec.srt_text}

    payload = build_result_payload(rec)
    payload["queue"] = queue_payload(rec)
    payload["message"] = _status_message(rec)
    return payload


def _status_message(rec: TaskRecord) -> str:
    if rec.status == "queued":
        return f"排队中（前面 {rec.ahead} 个）"
    if rec.status == "running":
        if rec.chunks_total:
            return f"{rec.stage}（{rec.chunks_done}/{rec.chunks_total}）"
        return rec.stage
    if rec.status == "done":
        return "音频已提取" if rec.output_mode == "audio" else "转写完成"
    if rec.status == "stopped":
        return "已手动停止"
    return "转写失败"


async def _wait_task_done(task_id: str, poll: float = 0.4, timeout: Optional[float] = None) -> bool:
    started = time.time()
    # Long files are split into many chunks; the client (skill) sets its own
    # socket timeout, so avoid failing wait=true prematurely here.
    limit = timeout or 86400
    while True:
        rec = TASKS.get(task_id)
        if rec is None:
            raise AppError(404, "task_missing", "没有找到该任务")
        if rec.status == "done":
            return True
        if rec.status == "failed":
            return False
        if rec.status == "stopped":
            return False
        if time.time() - started > limit:
            raise AppError(504, "wait_timeout", "等待任务完成超时", "长音频请调大单段超时或使用轮询接口。")
        await asyncio.sleep(poll)


@app.get("/task/{task_id}")
async def get_task(task_id: str, _: None = Depends(require_admin)):
    rec = get_task_record(task_id)
    if rec is None:
        raise AppError(404, "task_missing", "没有找到该任务")
    payload = build_result_payload(rec)
    payload["queue"] = queue_payload(rec)
    payload["message"] = _status_message(rec)
    return payload


# ============================================================ task history
def _task_summary(row: Dict[str, Any]) -> Dict[str, Any]:
    task_id = str(row.get("task_id") or "")
    live = TASKS.get(task_id)
    status = live.status if live is not None else str(row.get("status") or "")
    stage = live.stage if live is not None else str(row.get("stage") or "")
    progress = live.progress if live is not None else int(row.get("progress") or 0)
    chunks_done = live.chunks_done if live is not None else int(row.get("chunks_done") or 0)
    return {
        "task_id": task_id,
        "original_filename": row.get("original_filename") or "",
        "audio_url": _task_audio_url(task_id),
        "status": status,
        "stage": stage,
        "progress": progress,
        "created_at": row.get("created_at"),
        "finished_at": row.get("finished_at"),
        "duration_sec": row.get("duration_sec"),
        "duration_hms": format_hms(row.get("duration_sec")),
        "elapsed_sec": row.get("elapsed_sec"),
        "rich_text": bool(row.get("rich_text")),
        "size_bytes": row.get("size_bytes") or 0,
        "backend": row.get("backend") or "cpu",
        "chunks_total": row.get("chunks_total") or 0,
        "chunks_done": chunks_done,
        "has_result": bool(row.get("srt_path") or row.get("txt_path")),
        "has_transcript": bool(row.get("srt_path") or row.get("txt_path") or row.get("json_path")),
        "has_source": bool(row.get("saved_path")),
        "has_extracted_audio": bool(row.get("audio_path")),
        "split_used": bool(row.get("split_used")),
        "stop_requested": bool(row.get("stop_requested")) or bool(live and live.stop_requested),
        "error": row.get("error") or "",
        "error_code": row.get("error_code") or "",
    }


@app.get("/api/tasks")
async def api_tasks(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    q: str = Query(""),
    _: None = Depends(require_session),
):
    rows = store.list_tasks(limit, offset, q)
    return {
        "tasks": [_task_summary(row) for row in rows],
        "total": store.count_tasks(q),
        "limit": limit,
        "offset": offset,
    }


@app.get("/api/tasks/{task_id}")
async def api_task_detail(task_id: str, _: None = Depends(require_session)):
    rec = get_task_record(task_id)
    if rec is None:
        raise AppError(404, "task_missing", "没有找到该任务")
    if not rec.srt_text and not rec.segments:
        chunks = store.load_chunks(task_id)
        if chunks:
            merged: List[dict] = []
            for index in sorted(chunks):
                merged.extend(chunks[index].get("segments") or [])
            if merged:
                rec = rec.model_copy(update={
                    "segments": normalize_segments(merged),
                    "srt_text": build_srt(merged),
                    "text": "\n".join(
                        str(seg.get("text", "")).strip() for seg in merged
                    ).strip(),
                })
    payload = build_result_payload(rec)
    payload["queue"] = queue_payload(rec)
    payload["message"] = _status_message(rec)
    return payload


@app.get("/api/tasks/{task_id}/audio")
async def api_task_audio(task_id: str, _: None = Depends(require_session)):
    rec = get_task_record(task_id)
    if rec is None:
        raise AppError(404, "task_missing", "没有找到该任务")
    candidates = [rec.audio_path, str(rec.saved_path)]
    target: Optional[Path] = None
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            target = Path(candidate)
            break
    if target is None:
        raise AppError(404, "file_missing", "音频文件不存在或已被清理")
    media_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
    return FileResponse(target, media_type=media_type)


def _rich_tag_prefix(segment: Dict[str, Any]) -> str:
    """Rebuild the SenseVoice ``<|...|>`` prefix from structured segment fields."""
    tags = segment.get("tags")
    if isinstance(tags, (list, tuple)) and tags:
        return "".join(f"<|{tag}|>" for tag in tags if tag)
    order = ("lang", "emotion", "event", "itn")
    bits = [str(segment[field]) for field in order if segment.get(field)]
    return "".join(f"<|{bit}|>" for bit in bits)


def _export_transcript(rec: TaskRecord, fmt: str, rich: bool) -> str:
    segments = list(rec.segments or [])
    srt_text = rec.srt_text
    text = rec.text
    # Legacy records may only have files on disk, not the text in SQLite.
    if not segments and not srt_text and rec.srt_path and Path(rec.srt_path).is_file():
        try:
            srt_text = Path(rec.srt_path).read_text(encoding="utf-8")
        except OSError:
            srt_text = ""
    if not text and rec.txt_path and Path(rec.txt_path).is_file():
        try:
            text = Path(rec.txt_path).read_text(encoding="utf-8")
        except OSError:
            text = ""
    if not segments and srt_text:
        segments = parse_srt(srt_text)
    if not rich:
        if fmt == "srt":
            return srt_text or build_srt(segments)
        return text or "\n".join(
            str(segment.get("text", "")).strip() for segment in segments
        ).strip()

    if fmt == "srt":
        lines: List[str] = []
        for index, segment in enumerate(segments, 1):
            start = segment.get("start")
            end = segment.get("end")
            start_text = start if isinstance(start, str) else format_ts(float(start or 0))
            end_text = end if isinstance(end, str) else format_ts(float(end or 0))
            body = _rich_tag_prefix(segment) + str(segment.get("text", "")).strip()
            lines.extend([str(index), f"{start_text} --> {end_text}", body, ""])
        return "\n".join(lines).strip() + ("\n" if lines else "")
    return "\n".join(
        _rich_tag_prefix(segment) + str(segment.get("text", "")).strip()
        for segment in segments
    ).strip()


@app.get("/api/tasks/{task_id}/export/{fmt}")
async def api_task_export(
    task_id: str,
    fmt: str,
    rich: bool = Query(True),
    _: None = Depends(require_session),
):
    """Download SRT/TXT with optional rich-text tags.

    The files written on disk stay plain text. This endpoint renders the
    requested flavour on demand so the original SRT/TXT never has to change.
    """
    fmt = (fmt or "").lower()
    if fmt not in ("srt", "txt"):
        raise AppError(400, "bad_format", "仅支持导出 srt 或 txt")
    rec = get_task_record(task_id)
    if rec is None:
        raise AppError(404, "task_missing", "没有找到该任务")
    has_file = any(path and Path(path).is_file() for path in (rec.srt_path, rec.txt_path))
    if not rec.segments and not rec.srt_text and not rec.text and not has_file:
        raise AppError(404, "no_transcript", "该任务没有可导出的转写文本")
    body = _export_transcript(rec, fmt, bool(rich))
    suffix = ".rich." + fmt if rich else "." + fmt
    media_type = "application/x-subrip" if fmt == "srt" else "text/plain; charset=utf-8"
    filename = f"whaleasr-{task_id[:8]}{suffix}"
    return PlainTextResponse(
        body,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/api/tasks/{task_id}/stop")
async def api_task_stop(task_id: str, _: None = Depends(require_session)):
    rec = get_task_record(task_id)
    if rec is None:
        raise AppError(404, "task_missing", "没有找到该任务")
    if rec.status in ("done", "failed", "stopped"):
        return {"ok": True, "status": rec.status, "already": True}

    rec.stop_requested = True
    rec.stage = "正在停止"
    proc = _ACTIVE_PROCS.get(task_id)
    if proc is not None and proc.returncode is None:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
    if rec.status == "queued":
        rec.status = "stopped"
        rec.stage = "已停止"
        rec.finished_at = time.time()
        rec.error = "任务已被手动停止"
        rec.error_code = "stopped"
        store.delete_chunks(task_id)
    persist_task(rec)
    return {"ok": True, "status": rec.status, "stop_requested": True}


@app.post("/api/tasks/{task_id}/retry")
async def api_task_retry(task_id: str, _: None = Depends(require_session)):
    rec = get_task_record(task_id)
    if rec is None:
        raise AppError(404, "task_missing", "没有找到该任务")
    if rec.status in ("queued", "running"):
        raise AppError(409, "task_active", "任务正在进行中", "如需重新开始请先停止该任务。")
    if not rec.saved_path.is_file():
        raise AppError(404, "source_missing", "源文件不存在", "文件可能已被缓存清理，请重新上传。")
    rec.status = "queued"
    rec.stage = "重新排队"
    rec.progress = 0
    rec.chunks_done = 0
    rec.chunks_total = 0
    rec.elapsed_sec = None
    rec.vad_segments = None
    rec.stop_requested = False
    rec.started_at = None
    rec.finished_at = None
    rec.error = None
    rec.error_code = None
    rec.error_hint = None
    rec.worker_id = None
    TASKS[task_id] = rec
    persist_task(rec)
    await task_queue.put(InferTask(task_id=task_id))
    stats["received"] += 1
    stats["in_queue"] = task_queue.qsize()
    return {"ok": True, "status": "queued"}


@app.delete("/api/tasks/{task_id}")
async def api_task_delete(task_id: str, _: None = Depends(require_session)):
    rec = get_task_record(task_id)
    if rec is not None and rec.status == "running":
        raise AppError(409, "task_running", "任务正在运行", "请先停止任务再删除记录。")
    TASKS.pop(task_id, None)
    deleted = store.delete_task(task_id)
    if not deleted:
        raise AppError(404, "task_missing", "没有找到该任务")
    return {"ok": True, "deleted": task_id}


def _delete_task_file(raw_path: Optional[str], root: Path) -> Optional[int]:
    """Delete one task artifact; return its size, or None when nothing was removed."""
    if not raw_path:
        return None
    try:
        target = ensure_within(root, Path(str(raw_path)))
    except (AppError, OSError, ValueError):
        return None
    try:
        if not target.is_file():
            return None
        size = target.stat().st_size
        target.unlink()
    except OSError:
        return None
    try:
        root_res = root.resolve()
        parent = target.parent
        if parent != root_res and parent.parent == root_res and not any(parent.iterdir()):
            parent.rmdir()
    except OSError:
        pass
    return size


@app.post("/api/tasks/bulk-delete")
async def api_tasks_bulk_delete(payload: Dict[str, Any], _: None = Depends(require_session)):
    data = payload or {}
    task_ids = data.get("task_ids")
    if not isinstance(task_ids, list):
        raise AppError(400, "bad_request", "task_ids 必须是数组")
    delete_transcript = bool(data.get("delete_transcript", False))
    delete_source = bool(data.get("delete_source", False))
    delete_audio = bool(data.get("delete_audio", False))
    root = data_root()
    deleted: List[str] = []
    skipped: List[Dict[str, str]] = []
    files_deleted = 0
    files_freed = 0
    seen_paths = set()
    for raw in task_ids:
        task_id = str(raw or "").strip()
        if not task_id:
            continue
        rec = TASKS.get(task_id) or get_task_record(task_id)
        if rec is not None and rec.status in ("queued", "running"):
            skipped.append({"task_id": task_id, "reason": "任务正在进行中"})
            continue
        if rec is not None:
            paths: List[Optional[str]] = []
            if delete_transcript:
                paths.extend([rec.srt_path, rec.txt_path, rec.json_path])
            if delete_source:
                paths.append(str(rec.saved_path))
            if delete_audio:
                paths.append(rec.audio_path)
            for path in paths:
                if not path or path in seen_paths:
                    continue
                seen_paths.add(path)
                size = _delete_task_file(path, root)
                if size is not None:
                    files_deleted += 1
                    files_freed += size
        TASKS.pop(task_id, None)
        if store.delete_task(task_id):
            deleted.append(task_id)
        else:
            skipped.append({"task_id": task_id, "reason": "记录不存在"})
    return {
        "ok": True,
        "deleted": deleted,
        "deleted_count": len(deleted),
        "skipped": skipped,
        "files_deleted": files_deleted,
        "files_freed": files_freed,
        "files_freed_human": sysinfo.human_size(files_freed),
    }


# ============================================================ auth API
@app.get("/api/auth/status")
async def auth_status(request: Request):
    settings = get_settings()
    user = store.get_user()
    auth = _resolve_auth(request)
    authenticated = auth is not None and auth.get("kind") in (
        "session", "api_token", "legacy_token", "disabled"
    )
    return {
        "auth_enabled": bool(settings.auth_enabled),
        "initialized": user is not None,
        "authenticated": bool(authenticated),
        "username": (user or {}).get("username", ""),
        "must_change": bool(auth and auth.get("must_change")),
        "first_run": user is None,
        "password_policy": "至少 12 个字符，且包含大写字母、小写字母、数字、符号中的至少 3 类。",
    }


@app.post("/api/auth/setup")
async def auth_setup(payload: Dict[str, Any], request: Request):
    if store.has_user():
        raise AppError(409, "already_initialized", "管理员账户已存在", "请直接登录。")
    username = str((payload or {}).get("username") or "admin").strip() or "admin"
    password = str((payload or {}).get("password") or "")
    confirm = str((payload or {}).get("confirm") or "")
    if password != confirm:
        raise AppError(400, "password_mismatch", "两次输入的密码不一致")
    errors = store.password_errors(password)
    if errors:
        raise AppError(400, "weak_password", "密码强度不足", "；".join(errors))
    try:
        user = store.create_user(username, password, must_change=False)
    except ValueError as exc:
        raise AppError(400, "invalid_account", str(exc))
    raw = store.create_session(int(user["id"]))
    response = JSONResponse(
        {
            "ok": True,
            "username": user["username"],
            "credentials": f"用户名: {user['username']}\n密码: {password}",
        }
    )
    _set_session_cookie(response, raw, request)
    return response


@app.post("/api/auth/login")
async def auth_login(payload: Dict[str, Any], request: Request):
    ip = _client_ip(request)
    if _rate_limited(ip):
        raise AppError(429, "too_many_attempts", "登录失败次数过多", "请等待几分钟后再试。")
    username = str((payload or {}).get("username") or "").strip()
    password = str((payload or {}).get("password") or "")
    user = store.check_password(username, password)
    if not user:
        _record_login_failure(ip)
        raise AppError(401, "bad_credentials", "用户名或密码错误")
    _clear_login_failures(ip)
    raw = store.create_session(int(user["id"]))
    response = JSONResponse(
        {
            "ok": True,
            "username": user["username"],
            "must_change": bool(user["must_change"]),
        }
    )
    _set_session_cookie(response, raw, request)
    return response


@app.post("/api/auth/password")
async def auth_change_password(
    payload: Dict[str, Any],
    request: Request,
    _: None = Depends(require_session),
):
    auth = _resolve_auth(request)
    username = str((auth or {}).get("username") or "")
    user = store.get_user(username) or store.get_user()
    if user is None:
        raise AppError(400, "no_account", "管理员账户尚未初始化")
    current = str((payload or {}).get("current_password") or "")
    new_password = str((payload or {}).get("new_password") or "")
    confirm = str((payload or {}).get("confirm") or "")
    if new_password != confirm:
        raise AppError(400, "password_mismatch", "两次输入的新密码不一致")
    if auth and auth.get("kind") == "session":
        if not store.check_password(user["username"], current):
            raise AppError(401, "bad_credentials", "当前密码不正确")
    else:
        # API-token callers still need to prove they know the current password.
        if current and not store.check_password(user["username"], current):
            raise AppError(401, "bad_credentials", "当前密码不正确")
    errors = store.password_errors(new_password)
    if errors:
        raise AppError(400, "weak_password", "密码强度不足", "；".join(errors))
    if store.check_password(user["username"], new_password):
        raise AppError(400, "same_password", "新密码不能与当前密码相同")
    store.set_password(user["username"], new_password, must_change=False)
    # set_password() dropped all sessions; keep the current browser signed in.
    raw = store.create_session(int(user["id"]))
    response = JSONResponse(
        {
            "ok": True,
            "username": user["username"],
            "credentials": f"用户名: {user['username']}\n密码: {new_password}",
        }
    )
    _set_session_cookie(response, raw, request)
    return response


@app.post("/api/auth/logout")
async def auth_logout(request: Request):
    raw = request.cookies.get(SESSION_COOKIE)
    store.delete_session(raw)
    response = JSONResponse({"ok": True})
    _clear_session_cookie(response)
    return response


# ============================================================ API tokens
@app.get("/api/tokens")
async def api_tokens_list(_: None = Depends(require_session)):
    return {"tokens": [_public_token(row) for row in store.list_api_tokens()]}


@app.post("/api/tokens")
async def api_tokens_create(payload: Dict[str, Any], _: None = Depends(require_session)):
    name = str((payload or {}).get("name") or "").strip()
    note = str((payload or {}).get("note") or "")
    try:
        expires_days = int((payload or {}).get("expires_days") or 0)
    except (TypeError, ValueError):
        expires_days = 0
    if not name:
        raise AppError(400, "missing_name", "请填写令牌名称")
    token = store.create_api_token(name, note, expires_days)
    return {"ok": True, "token": token}


@app.post("/api/tokens/{token_id}/revoke")
async def api_tokens_revoke(token_id: str, _: None = Depends(require_session)):
    if not store.revoke_api_token(token_id):
        raise AppError(404, "token_missing", "令牌不存在或已吊销")
    return {"ok": True}


@app.delete("/api/tokens/{token_id}")
async def api_tokens_delete(token_id: str, _: None = Depends(require_session)):
    if not store.delete_api_token(token_id):
        raise AppError(404, "token_missing", "令牌不存在")
    return {"ok": True}


# ============================================================ download
@app.get("/download/{date}/{filename}")
async def download(date: str, filename: str, _: None = Depends(require_session)):
    if not re.fullmatch(r"\d{8}", date):
        raise AppError(400, "bad_date", "非法日期")
    safe_name = sanitize_filename(filename, default="")
    if not safe_name:
        raise AppError(400, "bad_filename", "非法文件名")
    root = data_root()
    target = ensure_within(root / date, root / date / safe_name)
    if not target.is_file():
        raise AppError(404, "file_missing", "文件不存在或已被清理")
    return FileResponse(target, filename=safe_name)


# ============================================================ OpenAI / Dify
@app.get("/v1/models")
async def openai_models(_: None = Depends(require_admin)):
    """Minimal model list so OpenAI-compatible clients (Dify) can validate."""
    return {
        "object": "list",
        "data": [
            {"id": "whisper-1", "object": "model", "created": 0, "owned_by": "whaleasr"},
            {"id": "whaleasr", "object": "model", "created": 0, "owned_by": "whaleasr"},
        ],
    }


@app.post("/v1/audio/transcriptions")
async def openai_transcriptions(
    file: UploadFile = File(...),
    model: str = Form("whisper-1"),
    language: str = Form(""),
    prompt: str = Form(""),
    response_format: str = Form("json"),
    temperature: float = Form(0.0),
    rich_text: Optional[bool] = Form(None),
    _: None = Depends(require_admin),
):
    """OpenAI-compatible endpoint used by Dify's Speech-to-Text provider."""
    data = await upload_and_transcribe(
        file=file, get="json_txt", wait=True, output="text",
        rich_text=rich_text, _=None,
    )
    fmt = (response_format or "json").strip().lower()
    text = data.get("text") or ""
    if fmt == "text":
        return PlainTextResponse(text)
    if fmt == "srt":
        return PlainTextResponse(
            data.get("srt_text") or "", media_type="application/x-subrip"
        )
    if fmt == "verbose_json":
        segments = parse_srt(data.get("srt_text") or "")
        return {
            "task": "transcribe",
            "language": language or "auto",
            "duration": (data.get("input") or {}).get("duration_sec"),
            "text": text,
            "segments": [
                {
                    "id": index + 1,
                    "start": segment["start"],
                    "end": segment["end"],
                    "text": segment["text"],
                }
                for index, segment in enumerate(segments)
            ],
        }
    return {"text": text}


# ============================================================ realtime / streaming
@app.get("/api/stream/status")
async def stream_status(_: None = Depends(require_login)):
    return await asyncio.to_thread(streaming.get_server().status)


@app.post("/api/stream/start")
async def stream_start(_: None = Depends(require_login)):
    try:
        return await asyncio.to_thread(streaming.get_server().ensure_started)
    except streaming.StreamError as exc:
        raise AppError(
            500,
            "stream_unavailable",
            "实时转写服务启动失败",
            str(exc),
        )


@app.post("/api/stream/stop")
async def stream_stop(_: None = Depends(require_login)):
    await asyncio.to_thread(streaming.get_server().stop)
    return {"ok": True}


@app.websocket("/v1/realtime")
async def realtime_proxy(ws: WebSocket):
    """Proxy the browser WebSocket to the local sensevoice-server.

    Keeping the browser on the WhaleASR origin means LAN/remote deployments do
    not need to expose the unauthenticated C++ server port.
    """
    settings = get_settings()
    if settings.auth_enabled:
        user = store.verify_session(ws.cookies.get(SESSION_COOKIE))
        if not user:
            await ws.close(code=1008, reason="login required")
            return

    try:
        info = await asyncio.to_thread(streaming.get_server().ensure_started)
    except streaming.StreamError as exc:
        await ws.accept()
        await ws.send_text(json.dumps({
            "type": "error",
            "error": {"message": str(exc)},
        }, ensure_ascii=False))
        await ws.close(code=1011)
        return

    try:
        import websockets
    except ImportError:
        await ws.accept()
        await ws.send_text(json.dumps({
            "type": "error",
            "error": {"message": "缺少 websockets 依赖，请运行 uv sync 或 pip install websockets"},
        }, ensure_ascii=False))
        await ws.close(code=1011)
        return

    await ws.accept()
    uri = f"ws://127.0.0.1:{info['port']}/v1/realtime?intent=transcription"

    async def client_to_server(backend) -> None:
        while True:
            message = await ws.receive()
            if message["type"] == "websocket.disconnect":
                return
            text = message.get("text")
            if text is not None:
                await backend.send(text)
                continue
            data = message.get("bytes")
            if data is not None:
                await backend.send(data)

    async def server_to_client(backend) -> None:
        async for message in backend:
            if isinstance(message, bytes):
                await ws.send_bytes(message)
            else:
                await ws.send_text(message)

    try:
        async with websockets.connect(
            uri,
            max_size=None,
            ping_interval=20,
            ping_timeout=20,
            open_timeout=15,
        ) as backend:
            tasks = [
                asyncio.create_task(client_to_server(backend)),
                asyncio.create_task(server_to_client(backend)),
            ]
            _done, pending = await asyncio.wait(
                tasks, return_when=asyncio.FIRST_COMPLETED
            )
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
    except WebSocketDisconnect:
        pass
    except Exception as exc:  # noqa: BLE001 - report instead of a silent close
        try:
            await ws.send_text(json.dumps({
                "type": "error",
                "error": {"message": f"流式服务连接失败：{exc}"},
            }, ensure_ascii=False))
        except Exception:  # noqa: BLE001
            pass
    finally:
        try:
            await ws.close()
        except Exception:  # noqa: BLE001
            pass


# ============================================================ environment
@app.get("/api/env")
async def api_env(_: None = Depends(require_session)):
    settings = get_settings()
    paths = effective_paths(settings)
    ffmpeg = detect_ffmpeg(settings)
    root = data_root()
    storage = storage_mgr.usage(root)
    storage["disk"] = sysinfo.disk_info(str(root))

    llama = sysinfo.path_status(paths["llama_bin"])
    avx2_bin = sysinfo.path_status(paths["llama_bin_avx2"])
    cuda_bin = sysinfo.path_status(paths["llama_bin_cuda"])
    vulkan_bin = sysinfo.path_status(paths["llama_bin_vulkan"])
    model = sysinfo.path_status(paths["model_path"])
    vad = sysinfo.path_status(paths["vad_path"])

    acceleration = sysinfo.acceleration_info()
    cpu = acceleration.get("cpu") or sysinfo.cpu_info()
    backend = resolve_backend(settings, acceleration)

    warnings: List[str] = []
    if not llama["is_file"]:
        warnings.append("CPU 推理二进制不存在，无法转写；请检查 LLAMA_BIN / 设置页路径。")
    if cpu.get("avx2") is True and not avx2_bin["is_file"]:
        warnings.append("CPU 支持 AVX2，但 AVX2 版二进制不存在；自动模式会使用通用 CPU 版。")
    if not model["is_file"]:
        warnings.append("SenseVoice GGUF 模型不存在，无法转写。")
    if not vad["is_file"]:
        warnings.append("FSMN-VAD 模型不存在，长音频分段效果会变差。")
    if not ffmpeg["found"]:
        warnings.append("未检测到 ffmpeg：m4a/opus/视频和长音频自动切分不可用。")
    for warning in backend["warnings"]:
        if warning not in warnings:
            warnings.append(warning)

    return {
        "system": sysinfo.system_info(),
        "cpu": cpu,
        "acceleration": {
            "nvidia": acceleration.get("nvidia", {}),
            "vulkan": acceleration.get("vulkan", {}),
            "gpu_available": acceleration.get("gpu_available", False),
        },
        "backend": backend,
        "ffmpeg": ffmpeg,
        "paths": {
            "llama": llama,
            "avx2": avx2_bin,
            "cuda": cuda_bin,
            "vulkan": vulkan_bin,
            "model": model,
            "vad": vad,
            "data_dir": sysinfo.path_status(str(root), kind="dir"),
            "db": sysinfo.path_status(str(store.db_path())),
        },
        "storage": storage,
        "formats": supported_summary(),
        "install": can_install(),
        "settings": {
            "autosplit_enabled": settings.autosplit_enabled,
            "autosplit_threshold_min": settings.autosplit_threshold_min,
            "autosplit_chunk_min": settings.autosplit_chunk_min,
            "max_upload_mb": settings.max_upload_mb,
            "max_storage_mb": settings.max_storage_mb,
            "infer_timeout_sec": settings.infer_timeout_sec,
            "infer_concurrency": settings.infer_concurrency,
            "inference_backend": settings.inference_backend,
            "auth_enabled": settings.auth_enabled,
        },
        "warnings": warnings,
    }


@app.get("/stats")
async def get_stats(_: None = Depends(require_session)):
    # Keep this endpoint cheap: the UI polls it every few seconds.
    return {
        **stats,
        "queue_size": task_queue.qsize(),
        "concurrency": get_settings().infer_concurrency,
        "tasks_total": len(TASKS),
    }


@app.get("/health")
async def health(
    request: Request,
    x_admin_token: Optional[str] = Header(None, alias="X-Admin-Token"),
    authorization: Optional[str] = Header(None),
):
    # The Docker health check connects from 127.0.0.1. External probes must
    # authenticate like every other endpoint.
    if not _is_loopback(request):
        await require_login(request, x_admin_token, authorization)
    return {
        "status": "ok",
        "app": "whaleasr",
        "version": updater.version_info()["version"],
        "time": datetime.now().isoformat(),
    }


# ============================================================ settings
@app.post("/api/backend/reset")
async def api_backend_reset(_: None = Depends(require_session)):
    _backend_cooldown.clear()
    return {"ok": True, "backend": resolve_backend()}


@app.get("/api/settings")
async def get_settings_api(_: None = Depends(require_session)):
    return public_settings()


@app.put("/api/settings")
async def put_settings(payload: Dict[str, Any], _: None = Depends(require_session)):
    allowed = set(Settings.model_fields)
    patch = {key: value for key, value in (payload or {}).items() if key in allowed}
    try:
        updated = save_settings(patch)
    except Exception as exc:
        raise AppError(400, "invalid_settings", f"设置保存失败：{exc}")

    if "inference_backend" in patch:
        _backend_cooldown.clear()
    if {"db_path", "data_dir"} & set(patch):
        try:
            store.reset_cache()
            store.migrate_legacy_admin_token(updated.admin_token)
        except Exception as exc:  # noqa: BLE001
            raise AppError(400, "invalid_db", f"数据库路径不可用：{exc}")
    elif "admin_token" in patch:
        store.migrate_legacy_admin_token(updated.admin_token)

    cleanup_result = None
    if {"max_storage_mb", "max_age_hours", "cleanup_keep_text"} & set(patch):
        try:
            cleanup_result = await asyncio.to_thread(
                storage_mgr.enforce,
                data_root(),
                updated.cleanup_keep_text,
                updated.max_storage_mb * 1024 * 1024,
                updated.max_age_hours,
            )
        except Exception:
            cleanup_result = None

    return {"ok": True, "settings": public_settings(updated), "cleanup": cleanup_result}


# ============================================================ version / update
@app.get("/api/system/info")
async def api_system_info(_: None = Depends(require_login)):
    settings = get_settings()
    info = updater.version_info()
    base = (settings.update_base_url or "").strip()
    return {
        **info,
        "update_base_url": base,
        "update_auto_check": settings.update_auto_check,
        "releases_url": "/releases/",
        "apply_state": updater.apply_state(),
    }


@app.get("/api/system/update/state")
async def api_update_state(_: None = Depends(require_session)):
    return updater.apply_state()


@app.get("/api/system/update/check")
async def api_update_check(_: None = Depends(require_session)):
    base = (get_settings().update_base_url or "").strip()
    try:
        return await asyncio.to_thread(updater.check_for_update, base)
    except updater.UpdateError as exc:
        raise AppError(502, exc.code, exc.message, exc.hint) from exc


@app.post("/api/system/update/apply")
async def api_update_apply(
    payload: Optional[Dict[str, Any]] = None,
    _: None = Depends(require_session),
):
    payload = payload or {}
    base = str(payload.get("source") or "").strip() or (
        get_settings().update_base_url or ""
    ).strip()
    restart = payload.get("restart", True) is not False
    try:
        return await asyncio.to_thread(
            updater.apply_update,
            base,
            str(data_root()),
            restart=restart,
        )
    except updater.UpdateError as exc:
        raise AppError(400, exc.code, exc.message, exc.hint) from exc


# ============================================================ ffmpeg
@app.get("/api/ffmpeg")
async def get_ffmpeg(_: None = Depends(require_session)):
    return detect_ffmpeg(use_cache=False)


@app.post("/api/ffmpeg/detect")
async def post_ffmpeg_detect(_: None = Depends(require_session)):
    return detect_ffmpeg(use_cache=False)


@app.post("/api/ffmpeg/path")
async def post_ffmpeg_path(payload: Dict[str, Any], _: None = Depends(require_session)):
    path = str((payload or {}).get("path") or "")
    info = set_ffmpeg_path(path)
    save_settings({"ffmpeg_path": path.strip()})
    return {"ok": True, "ffmpeg": info}


@app.post("/api/ffmpeg/install")
async def post_ffmpeg_install(payload: Dict[str, Any], _: None = Depends(require_session)):
    settings = get_settings()
    if not settings.allow_web_install:
        raise AppError(403, "install_disabled", "网页安装已关闭", "可在「设置」中打开 allow_web_install，或手动安装 ffmpeg。")
    payload = payload or {}
    method = str(payload.get("method") or "").lower()
    url = str(payload.get("url") or "")
    result = await asyncio.to_thread(install_ffmpeg, method, url)
    return result


# ============================================================ storage
@app.get("/api/storage")
async def api_storage(_: None = Depends(require_session)):
    settings = get_settings()
    data = storage_mgr.scan(data_root())
    data["quota"] = {
        "max_storage_mb": settings.max_storage_mb,
        "max_age_hours": settings.max_age_hours,
        "cleanup_keep_text": settings.cleanup_keep_text,
    }
    return data


@app.delete("/api/storage/file")
async def api_storage_delete_file(
    date: str,
    name: str,
    _: None = Depends(require_session),
):
    try:
        result = storage_mgr.delete_file(data_root(), date, name)
    except FileNotFoundError:
        raise AppError(404, "file_missing", "文件不存在")
    except ValueError as exc:
        raise AppError(400, "bad_path", str(exc))
    return {"ok": True, **result}


@app.delete("/api/storage/day/{date}")
async def api_storage_delete_day(date: str, _: None = Depends(require_session)):
    try:
        result = storage_mgr.delete_day(data_root(), date)
    except FileNotFoundError:
        raise AppError(404, "day_missing", "日期目录不存在")
    except ValueError as exc:
        raise AppError(400, "bad_path", str(exc))
    return {"ok": True, **result}


@app.post("/api/storage/bulk-delete")
async def api_storage_bulk_delete(payload: Dict[str, Any], _: None = Depends(require_session)):
    items = (payload or {}).get("items")
    if not isinstance(items, list):
        raise AppError(400, "bad_request", "items 必须是数组")
    deleted: List[Dict[str, str]] = []
    skipped: List[Dict[str, str]] = []
    freed = 0
    for item in items:
        if not isinstance(item, dict):
            continue
        date = str(item.get("date") or "")
        name = str(item.get("name") or "")
        try:
            result = storage_mgr.delete_file(data_root(), date, name)
        except FileNotFoundError:
            skipped.append({"date": date, "name": name, "reason": "文件不存在"})
            continue
        except ValueError as exc:
            skipped.append({"date": date, "name": name, "reason": str(exc)})
            continue
        freed += int(result.get("freed") or 0)
        deleted.append({"date": date, "name": name})
    return {
        "ok": True,
        "deleted": deleted,
        "deleted_count": len(deleted),
        "skipped": skipped,
        "freed": freed,
        "freed_human": sysinfo.human_size(freed),
    }


@app.post("/api/storage/cleanup")
async def api_storage_cleanup(payload: Optional[Dict[str, Any]] = None, _: None = Depends(require_session)):
    settings = get_settings()
    dry_run = bool((payload or {}).get("dry_run", False))
    result = await asyncio.to_thread(
        storage_mgr.cleanup,
        data_root(),
        settings.cleanup_keep_text,
        settings.max_storage_mb * 1024 * 1024,
        settings.max_age_hours,
        dry_run,
    )
    return result


# ============================================================ skill export
def _resolve_skill_token(token_id: str, token: str) -> str:
    """Return a verified, active token for the generated skill config.

    The browser should pass ``token_id`` (the raw token never needs to appear in
    the URL); pasted tokens are accepted for compatibility and validated too.
    """
    token_id = (token_id or "").strip()
    raw = (token or "").strip()
    row: Optional[Dict[str, Any]] = None

    if token_id:
        row = store.get_api_token(token_id)
        if not row or not row.get("active"):
            raise AppError(
                401,
                "token_invalid",
                "所选令牌无效、已吊销或已过期",
                "请到「令牌管理」选择有效令牌，或新建一个令牌后再导出。",
            )
    elif raw:
        row = store.find_api_token(raw)
        if row is None:
            settings = get_settings()
            legacy = (settings.admin_token or "").strip()
            if legacy and hmac.compare_digest(raw, legacy):
                row = {"token": raw, "id": "", "name": "legacy", "active": True}
        if row is None:
            raise AppError(
                401,
                "token_invalid",
                "令牌无效、已吊销或已过期",
                "请到「令牌管理」重新创建令牌，或检查是否复制完整。",
            )
    else:
        raise AppError(
            400,
            "token_required",
            "导出 Skill 必须选择一个 API 令牌",
            "请先在「令牌管理」创建令牌，再回到「Skill 导出」选择；"
            "生成的 config.json 会带上该令牌。",
        )

    return str(row.get("token") or raw)


@app.get("/api/skill.zip")
async def api_skill_zip(
    request: Request,
    base_url: str = Query(""),
    token_id: str = Query(""),
    token: str = Query(""),
    timeout: int = Query(1800, ge=30, le=86400),
    _: None = Depends(require_admin),
):
    export_token = _resolve_skill_token(token_id, token)
    if not base_url:
        base_url = str(request.base_url).rstrip("/")
    data = skillgen.build_zip(base_url, export_token, timeout)
    return Response(
        content=data,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="whaleasr-transcribe-skill.zip"'},
    )


@app.get("/api/skill/preview")
async def api_skill_preview(
    base_url: str = Query("http://127.0.0.1:12888"),
    token_id: str = Query(""),
    token: str = Query(""),
    _: None = Depends(require_admin),
):
    # Preview is documentation only; still validate a supplied token so users
    # see the same error early instead of at download time.
    preview_token = ""
    if token_id or token:
        preview_token = _resolve_skill_token(token_id, token)
    return PlainTextResponse(skillgen.preview(base_url, preview_token))


# ============================================================ API docs (auth required)
@app.get("/openapi.json", include_in_schema=False)
async def openapi_schema(_: None = Depends(require_login)):
    return JSONResponse(app.openapi())


@app.get("/docs", include_in_schema=False)
async def api_docs(_: None = Depends(require_login)):
    return get_swagger_ui_html(
        openapi_url="/openapi.json",
        title="WhaleASR API 文档",
    )


@app.get("/redoc", include_in_schema=False)
async def api_redoc(_: None = Depends(require_login)):
    return get_redoc_html(
        openapi_url="/openapi.json",
        title="WhaleASR API 文档",
    )


# ============================================================ static
if STATIC_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")
if RELEASES_DIR.is_dir():
    app.mount("/releases", StaticFiles(directory=str(RELEASES_DIR), html=False), name="releases")


@app.get("/")
async def index():
    return RedirectResponse("/static/index.html")


def _generate_password(length: int = 18) -> str:
    alphabet = string.ascii_letters + string.digits + "!@#$%^&*()-_=+"
    while True:
        value = "".join(secrets.choice(alphabet) for _ in range(max(14, length)))
        if not store.password_errors(value):
            return value


def _cli_main() -> None:
    """Small maintenance CLI: password reset, token creation, or run the server."""
    parser = argparse.ArgumentParser(description="WhaleASR 鲸听 管理命令")
    parser.add_argument("--set-password", action="store_true", help="设置管理员密码（交互或 --password）")
    parser.add_argument("--reset-password", action="store_true", help="重置为随机临时密码，登录后强制修改")
    parser.add_argument("--username", default="", help="管理员用户名，默认沿用已有账户或 admin")
    parser.add_argument("--password", default="", help="配合 --set-password 使用（不建议写在命令历史里）")
    parser.add_argument("--create-token", metavar="NAME", default="", help="创建 API 令牌并打印")
    parser.add_argument("--list-tokens", action="store_true", help="列出所有 API 令牌")
    parser.add_argument("--host", default=os.environ.get("WHALEASR_HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "12888")))
    args, _unknown = parser.parse_known_args()

    if args.set_password or args.reset_password or args.create_token or args.list_tokens:
        store.init()
        existing = store.get_user()
        username = args.username or (existing or {}).get("username") or "admin"

        if args.set_password:
            password = args.password
            if not password:
                password = getpass.getpass("新密码: ")
                confirm = getpass.getpass("确认新密码: ")
                if password != confirm:
                    raise SystemExit("两次输入的密码不一致")
            errors = store.password_errors(password)
            if errors:
                raise SystemExit("密码强度不足：" + "；".join(errors))
            store.set_password(username, password, must_change=False)
            print(f"已更新账户：{username}")
            print(f"数据库：{store.db_path()}")
            print("请用新密码登录网页。")
            return

        if args.reset_password:
            password = _generate_password()
            store.set_password(username, password, must_change=True)
            print("已重置管理员密码（下次登录会强制修改）：")
            print(f"  用户名: {username}")
            print(f"  临时密码: {password}")
            print(f"  数据库: {store.db_path()}")
            return

        if args.create_token:
            token = store.create_api_token(args.create_token)
            print(f"已创建令牌：{token['name']}")
            print(f"  {token['token']}")
            return

        if args.list_tokens:
            rows = store.list_api_tokens()
            if not rows:
                print("暂无令牌。")
                return
            for row in rows:
                state = "有效" if row.get("active") else "已吊销/过期"
                print(f"{row['name']:<24} {state:<10} {row['token']}")
            return

    import uvicorn

    uvicorn.run(app, host=args.host, port=args.port, reload=False)


if __name__ == "__main__":
    _cli_main()


