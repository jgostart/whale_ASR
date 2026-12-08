"""Application settings and path resolution.

Everything that used to be hard-coded at import time now lives in a small
``settings.json`` file next to this module.  Environment variables still win,
which keeps the container image configurable without touching the file.

Priority (high -> low):
    environment variable  >  settings.json  >  auto-detected default
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import sys
import threading
from pathlib import Path
from typing import Any, Dict, Optional

from pydantic import BaseModel, Field, field_validator

PROJECT_ROOT = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
FUNASR_ROOT = PROJECT_ROOT.parent
ENGINE_ROOT = FUNASR_ROOT / "engine"
MODEL_ROOT = FUNASR_ROOT / "funasr-gguf"
SETTINGS_FILE = Path(
    os.environ.get("SETTINGS_FILE") or (PROJECT_ROOT / "settings.json")
).expanduser()

# ---------------------------------------------------------------- file types
# Formats the llama.cpp binary can read natively through miniaudio.
AUDIO_NATIVE = {".wav", ".mp3", ".flac"}
# Formats that need ffmpeg to be decoded/normalised first.
AUDIO_NEEDS_FFMPEG = {
    ".m4a", ".aac", ".opus", ".ogg", ".oga", ".wma", ".amr", ".aiff",
    ".aif", ".caf", ".mka", ".mp2", ".ac3", ".dts",
}
VIDEO_EXTS = {
    ".mp4", ".mkv", ".mov", ".avi", ".webm", ".flv", ".wmv", ".m4v",
    ".ts", ".mpg", ".mpeg", ".3gp", ".3g2", ".rmvb", ".rm", ".vob", ".ogv",
}
TEXT_EXTS = {".srt", ".txt", ".json"}
MEDIA_EXTS = AUDIO_NATIVE | AUDIO_NEEDS_FFMPEG | VIDEO_EXTS
ALL_UPLOAD_EXTS = AUDIO_NATIVE | AUDIO_NEEDS_FFMPEG | VIDEO_EXTS


def classify_ext(suffix: str) -> str:
    suffix = (suffix or "").lower()
    if suffix in AUDIO_NATIVE:
        return "audio_native"
    if suffix in AUDIO_NEEDS_FFMPEG:
        return "audio_ffmpeg"
    if suffix in VIDEO_EXTS:
        return "video"
    if suffix in TEXT_EXTS:
        return "text"
    return "unknown"


# ------------------------------------------------------------------ defaults
def _which(name: str) -> str:
    return shutil.which(name) or ""


def _llama_exe() -> str:
    return "llama-funasr-sensevoice.exe" if platform.system() == "Windows" else "llama-funasr-sensevoice"


def _first_existing(candidates: list[Path]) -> str:
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return ""


def _avx2_candidates(exe: str) -> list[Path]:
    return [
        ENGINE_ROOT / "funasr-llamacpp-windows-x64-avx2" / exe,
        ENGINE_ROOT / "funasr-llamacpp-linux-x64-avx2" / exe,
        FUNASR_ROOT / "funasr-llamacpp-windows-x64-avx2" / exe,
        FUNASR_ROOT / "funasr-llamacpp-linux-x64-avx2" / exe,
        Path("/app/bin/avx2") / exe,
        PROJECT_ROOT / "bin" / "avx2" / exe,
    ]


def _generic_candidates(exe: str) -> list[Path]:
    return [
        ENGINE_ROOT / "funasr-llamacpp-windows-x64-cpu" / exe,
        ENGINE_ROOT / "funasr-llamacpp-windows-x64" / exe,
        ENGINE_ROOT / "funasr-llamacpp-linux-x64" / exe,
        ENGINE_ROOT / "funasr-llamacpp-linux-arm64" / exe,
        FUNASR_ROOT / "funasr-llamacpp-windows-x64-cpu" / exe,
        FUNASR_ROOT / "funasr-llamacpp-windows-x64" / exe,
        FUNASR_ROOT / "funasr-llamacpp-linux-x64" / exe,
        FUNASR_ROOT / "funasr-llamacpp-linux-arm64" / exe,
        Path("/app/bin/cpu") / exe,
        Path("/app/bin") / exe,
        PROJECT_ROOT / "bin" / exe,
        PROJECT_ROOT / "runtime" / exe,
        Path("/usr/local/bin") / exe,
    ]


def default_llama_bin() -> str:
    """Baseline / generic CPU binary (no AVX2 requirement)."""
    env = os.environ.get("LLAMA_BIN")
    if env:
        return str(Path(env).expanduser())
    exe = _llama_exe()
    generic = _generic_candidates(exe)
    found = _first_existing(generic)
    if found:
        return found
    # Keep old installs working: if no generic binary exists but an AVX2
    # package does, still return it so CPU mode remains usable.
    avx2 = _first_existing(_avx2_candidates(exe))
    if avx2:
        return avx2
    on_path = _which(exe.removesuffix(".exe"))
    if on_path:
        return on_path
    return str(generic[0])


def default_llama_bin_avx2() -> str:
    """AVX2-optimised CPU binary; only usable when the CPU supports AVX2."""
    env = os.environ.get("LLAMA_BIN_AVX2")
    if env:
        return str(Path(env).expanduser())
    exe = _llama_exe()
    candidates = _avx2_candidates(exe)
    found = _first_existing(candidates)
    if found:
        return found
    current = default_llama_bin()
    if "avx2" in current.lower():
        return current
    return str(candidates[0])


def default_llama_bin_cuda() -> str:
    env = os.environ.get("LLAMA_BIN_CUDA")
    if env:
        return str(Path(env).expanduser())
    exe = "llama-funasr-sensevoice.exe" if platform.system() == "Windows" else "llama-funasr-sensevoice"
    candidates = [
        ENGINE_ROOT / "funasr-llamacpp-windows-x64-cuda" / exe,
        ENGINE_ROOT / "funasr-llamacpp-windows-x64-cuda-blackwell" / exe,
        ENGINE_ROOT / "funasr-llamacpp-linux-x64-cuda" / exe,
        Path("/app/bin/cuda") / exe,
        FUNASR_ROOT / "funasr-llamacpp-windows-x64-cuda" / exe,
        FUNASR_ROOT / "funasr-llamacpp-windows-x64-cuda-blackwell" / exe,
        FUNASR_ROOT / "funasr-llamacpp-linux-x64-cuda" / exe,
        PROJECT_ROOT / "bin" / "cuda" / exe,
    ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return str(candidates[0])


def default_llama_bin_vulkan() -> str:
    env = os.environ.get("LLAMA_BIN_VULKAN")
    if env:
        return str(Path(env).expanduser())
    exe = "llama-funasr-sensevoice.exe" if platform.system() == "Windows" else "llama-funasr-sensevoice"
    candidates = [
        ENGINE_ROOT / "funasr-llamacpp-windows-x64-vulkan" / exe,
        ENGINE_ROOT / "funasr-llamacpp-linux-x64-vulkan" / exe,
        Path("/app/bin/vulkan") / exe,
        FUNASR_ROOT / "funasr-llamacpp-windows-x64-vulkan" / exe,
        FUNASR_ROOT / "funasr-llamacpp-linux-x64-vulkan" / exe,
        PROJECT_ROOT / "bin" / "vulkan" / exe,
    ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return str(candidates[0])


def _stream_exe() -> str:
    return "sensevoice-server.exe" if platform.system() == "Windows" else "sensevoice-server"


def default_stream_bin() -> str:
    """Generic CPU streaming server (SSE4.2 baseline, safe on any x64)."""
    env = os.environ.get("STREAM_BIN")
    if env:
        return str(Path(env).expanduser())
    exe = _stream_exe()
    candidates = [
        ENGINE_ROOT / "sensevoice-server-windows-x64" / exe,
        ENGINE_ROOT / "sensevoice-server-linux-x64" / exe,
        ENGINE_ROOT / "funasr-llamacpp-windows-x64-cpu" / exe,
        ENGINE_ROOT / "funasr-llamacpp-linux-x64" / exe,
        FUNASR_ROOT / "sensevoice-server" / exe,
        PROJECT_ROOT / "bin" / exe,
        Path("/app/bin") / exe,
    ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return str(candidates[0])


def default_stream_bin_avx() -> str:
    """AVX-only streaming server (no AVX2 requirement)."""
    env = os.environ.get("STREAM_BIN_AVX")
    if env:
        return str(Path(env).expanduser())
    exe = _stream_exe()
    candidates = [
        ENGINE_ROOT / "sensevoice-server-windows-x64-avx" / exe,
        ENGINE_ROOT / "sensevoice-server-linux-x64-avx" / exe,
        PROJECT_ROOT / "bin" / "avx" / exe,
        Path("/app/bin/avx") / exe,
    ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return str(candidates[0])


def default_stream_bin_avx2() -> str:
    """AVX2/FMA/F16C/BMI2 streaming server; only run on AVX2-capable CPUs."""
    env = os.environ.get("STREAM_BIN_AVX2")
    if env:
        return str(Path(env).expanduser())
    exe = _stream_exe()
    candidates = [
        ENGINE_ROOT / "sensevoice-server-windows-x64-avx2" / exe,
        ENGINE_ROOT / "sensevoice-server-linux-x64-avx2" / exe,
        ENGINE_ROOT / "funasr-llamacpp-windows-x64-avx2" / exe,
        ENGINE_ROOT / "funasr-llamacpp-linux-x64-avx2" / exe,
        PROJECT_ROOT / "bin" / "avx2" / exe,
        Path("/app/bin/avx2") / exe,
    ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return str(candidates[0])


def default_model_path() -> str:
    env = os.environ.get("MODEL_PATH") or os.environ.get("SENSEVOICE_MODEL")
    if env:
        return str(Path(env).expanduser())
    candidates = [
        MODEL_ROOT / "sensevoice-small-q8.gguf",
        FUNASR_ROOT / "funasr-gguf" / "sensevoice-small-q8.gguf",
        PROJECT_ROOT / "models" / "sensevoice-small-q8.gguf",
        Path("/models") / "sensevoice-small-q8.gguf",
        Path("/app/models") / "sensevoice-small-q8.gguf",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return str(candidates[0])


def default_vad_path() -> str:
    env = os.environ.get("VAD_PATH")
    if env:
        return str(Path(env).expanduser())
    candidates = [
        MODEL_ROOT / "fsmn-vad.gguf",
        FUNASR_ROOT / "funasr-gguf" / "fsmn-vad.gguf",
        PROJECT_ROOT / "models" / "fsmn-vad.gguf",
        Path("/models") / "fsmn-vad.gguf",
        Path("/app/models") / "fsmn-vad.gguf",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return str(candidates[0])


def default_data_dir() -> str:
    env = os.environ.get("BASE_DIR") or os.environ.get("DATA_DIR")
    if env:
        return str(Path(env).expanduser())
    if Path("/data").is_dir() and os.access("/data", os.W_OK):
        return "/data"
    return str(PROJECT_ROOT / "storage")


def default_db_path() -> str:
    """SQLite lives next to settings.json so it survives cache cleanup."""
    env = os.environ.get("WHALEASR_DB") or os.environ.get("ASR_DB")
    if env:
        return str(Path(env).expanduser())
    return str(SETTINGS_FILE.parent / "whaleasr.db")


# ------------------------------------------------------------------ settings
class Settings(BaseModel):
    """Runtime-editable settings.  Paths left empty mean "auto-detect"."""

    llama_bin: str = ""
    llama_bin_avx2: str = ""
    llama_bin_cuda: str = ""
    llama_bin_vulkan: str = ""
    inference_backend: str = "auto"

    # Optional native realtime server (SenseVoice + FSMN-VAD over WebSocket).
    # ``stream_backend`` is independent from the offline ``inference_backend``:
    # auto prefers the AVX2 build when the CPU supports it.
    stream_bin: str = ""
    stream_backend: str = "auto"
    stream_port: int = Field(8040, ge=1024, le=65535)
    stream_threads: int = Field(0, ge=0, le=128)

    model_path: str = ""
    vad_path: str = ""
    ffmpeg_path: str = ""
    ffprobe_path: str = ""
    data_dir: str = ""
    db_path: str = ""

    @field_validator("inference_backend")
    @classmethod
    def _validate_backend(cls, value: str) -> str:
        value = (value or "auto").strip().lower()
        return value if value in {"auto", "cpu", "avx2", "cuda", "vulkan"} else "auto"

    @field_validator("stream_backend")
    @classmethod
    def _validate_stream_backend(cls, value: str) -> str:
        value = (value or "auto").strip().lower()
        return value if value in {"auto", "cpu", "avx", "avx2"} else "auto"

    infer_concurrency: int = Field(1, ge=1, le=32)
    infer_timeout_sec: int = Field(1800, ge=30, le=86400)

    autosplit_enabled: bool = True
    autosplit_threshold_min: int = Field(30, ge=1, le=1440)
    autosplit_chunk_min: int = Field(30, ge=1, le=1440)

    max_upload_mb: int = Field(4096, ge=1, le=204800)
    max_storage_mb: int = Field(0, ge=0)
    max_age_hours: int = Field(0, ge=0)
    cleanup_keep_text: bool = True

    keep_converted_wav: bool = False
    allow_web_install: bool = True
    rich_text_default: bool = False
    ui_language: str = ""
    auth_enabled: bool = True
    admin_token: str = ""

    # Release channel used by the "check for updates" card.  Empty means the
    # feature is off until an address is configured.  UPDATE_BASE_URL wins.
    update_base_url: str = ""
    update_auto_check: bool = True

    @field_validator("ui_language")
    @classmethod
    def _validate_language(cls, value: str) -> str:
        value = (value or "").strip().lower()
        return value if value in {"zh", "yue", "en", "ja", "ko"} else ""


_ENV_OVERRIDES = {
    "llama_bin": "LLAMA_BIN",
    "llama_bin_avx2": "LLAMA_BIN_AVX2",
    "llama_bin_cuda": "LLAMA_BIN_CUDA",
    "llama_bin_vulkan": "LLAMA_BIN_VULKAN",
    "inference_backend": "ASR_BACKEND",
    "stream_bin": "STREAM_BIN",
    "stream_backend": "STREAM_BACKEND",
    "stream_port": "STREAM_PORT",
    "stream_threads": "STREAM_THREADS",
    "model_path": "MODEL_PATH",
    "vad_path": "VAD_PATH",
    "ffmpeg_path": "FFMPEG_BIN",
    "ffprobe_path": "FFPROBE_BIN",
    "data_dir": "BASE_DIR",
    "db_path": "WHALEASR_DB",
    "update_base_url": "UPDATE_BASE_URL",
}


def _apply_env(settings: Settings) -> Settings:
    patch: Dict[str, Any] = {}
    for field, env_name in _ENV_OVERRIDES.items():
        value = os.environ.get(env_name)
        if value:
            patch[field] = value
    if os.environ.get("INFER_CONCURRENCY"):
        try:
            patch["infer_concurrency"] = max(1, min(32, int(os.environ["INFER_CONCURRENCY"])))
        except ValueError:
            pass
    if os.environ.get("ADMIN_TOKEN"):
        patch["admin_token"] = os.environ["ADMIN_TOKEN"]
    if os.environ.get("AUTH_ENABLED", "").strip().lower() in {"0", "false", "off", "no"}:
        patch["auth_enabled"] = False
    if os.environ.get("WHALEASR_AUTH", "").strip().lower() in {"0", "false", "off", "no", "disabled"}:
        patch["auth_enabled"] = False
    if os.environ.get("UPDATE_AUTO_CHECK", "").strip().lower() in {"0", "false", "off", "no"}:
        patch["update_auto_check"] = False
    return settings.model_copy(update=patch) if patch else settings


_lock = threading.RLock()
_cache: Optional[Settings] = None
_cache_stamp: Optional[tuple] = None


def _stamp() -> Optional[tuple]:
    try:
        stat = SETTINGS_FILE.stat()
        return (stat.st_mtime_ns, stat.st_size)
    except OSError:
        return None


def load_settings(force: bool = False) -> Settings:
    """Return the current settings, hot-reloading when the file changes."""
    global _cache, _cache_stamp
    with _lock:
        stamp = _stamp()
        if _cache is not None and not force and stamp == _cache_stamp:
            return _cache
        data: Dict[str, Any] = {}
        if SETTINGS_FILE.is_file():
            try:
                raw = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    data = raw
            except (OSError, ValueError):
                data = {}
        known = set(Settings.model_fields)
        data = {key: value for key, value in data.items() if key in known}
        try:
            settings = Settings(**data)
        except Exception:
            settings = Settings()
        settings = _apply_env(settings)
        _cache = settings
        _cache_stamp = stamp
        return settings


get_settings = load_settings


def save_settings(patch: Dict[str, Any]) -> Settings:
    """Merge ``patch`` into settings.json and return the new settings.

    Reads the raw file (without environment overrides) so that container env
    values such as ``LLAMA_BIN`` are never baked into settings.json.
    """
    global _cache, _cache_stamp
    with _lock:
        current: Dict[str, Any] = {}
        if SETTINGS_FILE.is_file():
            try:
                raw = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    known = set(Settings.model_fields)
                    current = {key: value for key, value in raw.items() if key in known}
            except (OSError, ValueError):
                current = {}
        for key, value in patch.items():
            if key in Settings.model_fields and value is not None:
                current[key] = value
        new_settings = Settings(**current)
        SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = SETTINGS_FILE.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps(new_settings.model_dump(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        tmp.replace(SETTINGS_FILE)
        _cache = None
        _cache_stamp = None
        return load_settings(force=True)


def effective_paths(settings: Optional[Settings] = None) -> Dict[str, str]:
    settings = settings or load_settings()
    return {
        "llama_bin": settings.llama_bin or default_llama_bin(),
        "llama_bin_avx2": settings.llama_bin_avx2 or default_llama_bin_avx2(),
        "llama_bin_cuda": settings.llama_bin_cuda or default_llama_bin_cuda(),
        "llama_bin_vulkan": settings.llama_bin_vulkan or default_llama_bin_vulkan(),
        "inference_backend": settings.inference_backend,
        "stream_bin": settings.stream_bin or default_stream_bin(),
        "stream_bin_avx": default_stream_bin_avx(),
        "stream_bin_avx2": default_stream_bin_avx2(),
        "stream_backend": settings.stream_backend,
        "stream_port": settings.stream_port,
        "stream_threads": settings.stream_threads,
        "model_path": settings.model_path or default_model_path(),
        "vad_path": settings.vad_path or default_vad_path(),
        "data_dir": settings.data_dir or default_data_dir(),
        "db_path": settings.db_path or default_db_path(),
        "ffmpeg_path": settings.ffmpeg_path,
        "ffprobe_path": settings.ffprobe_path,
    }


def public_settings(settings: Optional[Settings] = None) -> Dict[str, Any]:
    settings = settings or load_settings()
    data = settings.model_dump()
    data["admin_token_set"] = bool(settings.admin_token)
    data["admin_token"] = ""
    data["effective"] = effective_paths(settings)
    data["settings_file"] = str(SETTINGS_FILE)
    return data


# Compatibility for modules that only need the storage root.
def today_dir() -> Path:
    from datetime import datetime

    root = Path(effective_paths()["data_dir"])
    day = root / datetime.now().strftime("%Y%m%d")
    day.mkdir(parents=True, exist_ok=True)
    return day
