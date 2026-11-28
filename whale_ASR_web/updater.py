"""Version metadata and the built-in updater.

The updater is intentionally dependency-free so it also works in the minimal
Docker image.  A release server only has to expose a ``latest.json`` manifest
plus the two archives it references::

    latest.json
    whaleasr-backend-<version>.tar.gz   # *.py + version.json -> /app
    whaleasr-web-<version>.tar.gz       # static/           -> /app/static

``latest.json``::

    {
      "version": "0.2.0",
      "released_at": "2026-11-28T12:00:00+08:00",
      "notes": ["修复歌词滚动", "..."],
      "min_version": "0.1.0",
      "packages": {
        "backend": {"url": "whaleasr-backend-0.2.0.tar.gz",
                     "sha256": "...", "size": 123456},
        "frontend": {"url": "whaleasr-web-0.2.0.tar.gz",
                      "sha256": "...", "size": 234567}
      }
    }

URLs in ``packages`` may be absolute or relative to the manifest directory.
Packages are staged in ``<data>/updates`` and verified before anything in the
running installation is touched.  Every replaced file is backed up first, and a
failed install is rolled back.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

APP_ROOT = Path(__file__).resolve().parent
VERSION_FILE = APP_ROOT / "version.json"

MANIFEST_NAME = "latest.json"
MAX_MANIFEST_BYTES = 1024 * 1024
MAX_PACKAGE_BYTES = 512 * 1024 * 1024
KEEP_BACKUPS = 5
_PACKAGE_KEYS = ("backend", "frontend")
_BACKEND_SUFFIXES = {".py", ".json"}
_apply_lock = threading.Lock()
_apply_state: Dict[str, Any] = {"running": False, "version": "", "started_at": None}


class UpdateError(Exception):
    def __init__(self, code: str, message: str, hint: str = ""):
        super().__init__(message)
        self.code = code
        self.message = message
        self.hint = hint


# --------------------------------------------------------------- version info
def version_info() -> Dict[str, Any]:
    info: Dict[str, Any] = {
        "version": "0.0.0",
        "channel": "stable",
        "built_at": "",
    }
    try:
        raw = json.loads(VERSION_FILE.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            for key in ("version", "channel", "built_at"):
                value = raw.get(key)
                if isinstance(value, str) and value.strip():
                    info[key] = value.strip()
    except (OSError, ValueError):
        pass
    info["app_root"] = str(APP_ROOT)
    info["static_dir"] = str(APP_ROOT / "static")
    info["restart_auto"] = _can_auto_restart()
    info["frozen"] = bool(getattr(sys, "frozen", False))
    return info


def _can_auto_restart() -> bool:
    if os.environ.get("WHALEASR_RESTART_CMD", "").strip():
        return True
    return Path("/.dockerenv").exists()


def compare_versions(left: str, right: str) -> int:
    """Return -1/0/1 for dotted versions; unparsable tails compare as text."""
    def keys(value: str) -> List[Any]:
        parts: List[Any] = []
        for token in str(value or "").strip().lstrip("vV").replace("-", ".").split("."):
            if not token:
                continue
            number = ""
            for char in token:
                if char.isdigit():
                    number += char
                else:
                    break
            if number:
                parts.append(int(number))
            else:
                parts.append(token.lower())
        return parts

    a, b = keys(left), keys(right)
    for index in range(max(len(a), len(b))):
        av = a[index] if index < len(a) else 0
        bv = b[index] if index < len(b) else 0
        if isinstance(av, int) and isinstance(bv, int):
            if av != bv:
                return -1 if av < bv else 1
        else:
            sa, sb = str(av), str(bv)
            if sa != sb:
                return -1 if sa < sb else 1
    return 0


# ------------------------------------------------------------------- manifest
def _normalize_base(base_url: str) -> str:
    base = str(base_url or "").strip()
    if not base:
        raise UpdateError(
            "no_update_source",
            "还没有配置更新源地址",
            "请在「设置 → 版本与更新」里填写发布服务器地址，或设置 UPDATE_BASE_URL。",
        )
    if base.endswith(MANIFEST_NAME):
        base = base[: -len(MANIFEST_NAME)]
    base = base.rstrip("/")
    parsed = urlparse(base)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise UpdateError("invalid_update_source", f"更新源地址无效：{base}")
    return base


def fetch_manifest(base_url: str, timeout: int = 10) -> Dict[str, Any]:
    base = _normalize_base(base_url)
    url = base + "/" + MANIFEST_NAME
    request = Request(url, headers={"User-Agent": "WhaleASR-Updater/0.2"})
    try:
        with urlopen(request, timeout=timeout) as response:
            raw = response.read(MAX_MANIFEST_BYTES + 1)
    except Exception as exc:  # noqa: BLE001 - surface the network error verbatim
        raise UpdateError(
            "update_source_unreachable",
            f"无法访问更新源：{url}",
            str(exc),
        ) from exc
    if len(raw) > MAX_MANIFEST_BYTES:
        raise UpdateError("manifest_too_large", "更新清单过大，已拒绝")
    try:
        manifest = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise UpdateError("manifest_invalid", "更新清单不是合法的 JSON", str(exc)) from exc
    if not isinstance(manifest, dict):
        raise UpdateError("manifest_invalid", "更新清单格式不正确")
    if not str(manifest.get("version") or "").strip():
        raise UpdateError("manifest_invalid", "更新清单缺少 version 字段")
    return manifest


def _package_entry(manifest: Dict[str, Any], base: str, key: str) -> Optional[Dict[str, Any]]:
    packages = manifest.get("packages")
    if not isinstance(packages, dict):
        return None
    entry = packages.get(key)
    if not isinstance(entry, dict):
        return None
    url = str(entry.get("url") or "").strip()
    if not url:
        raise UpdateError("manifest_invalid", f"更新清单缺少 {key} 包地址")
    resolved = urljoin(base + "/", url)
    parsed = urlparse(resolved)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise UpdateError("manifest_invalid", f"{key} 包地址无效：{resolved}")
    return {
        "key": key,
        "url": resolved,
        "sha256": str(entry.get("sha256") or "").strip().lower(),
        "size": int(entry.get("size") or 0),
    }


def check_for_update(base_url: str) -> Dict[str, Any]:
    base = _normalize_base(base_url)
    manifest = fetch_manifest(base)
    current = version_info()["version"]
    latest = str(manifest.get("version") or "").strip()
    notes = manifest.get("notes")
    if isinstance(notes, str):
        notes = [notes]
    if not isinstance(notes, list):
        notes = []
    result: Dict[str, Any] = {
        "source": base,
        "current": current,
        "latest": latest,
        "update_available": compare_versions(latest, current) > 0,
        "released_at": str(manifest.get("released_at") or ""),
        "notes": [str(item) for item in notes],
        "min_version": str(manifest.get("min_version") or ""),
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "packages": {},
    }
    for key in _PACKAGE_KEYS:
        entry = _package_entry(manifest, base, key)
        if entry:
            result["packages"][key] = {
                "url": entry["url"],
                "sha256": entry["sha256"],
                "size": entry["size"],
            }
    if result["update_available"] and not result["packages"]:
        raise UpdateError("manifest_invalid", "更新清单缺少可下载的前端/后端包")
    return result


# ------------------------------------------------------------------- download
def _download(url: str, target: Path, expected_sha256: str, expected_size: int) -> None:
    digest = hashlib.sha256()
    total = 0
    request = Request(url, headers={"User-Agent": "WhaleASR-Updater/0.2"})
    with urlopen(request, timeout=60) as response, target.open("wb") as handle:
        while True:
            chunk = response.read(1024 * 256)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_PACKAGE_BYTES:
                raise UpdateError("package_too_large", "更新包过大，已拒绝")
            digest.update(chunk)
            handle.write(chunk)
    if expected_size and total != expected_size:
        raise UpdateError(
            "package_size_mismatch",
            f"更新包大小不一致：期望 {expected_size}，实际 {total}",
        )
    actual = digest.hexdigest()
    if expected_sha256 and actual != expected_sha256:
        raise UpdateError(
            "package_checksum_mismatch",
            "更新包校验失败（sha256 不一致）",
            f"期望 {expected_sha256}，实际 {actual}",
        )


def _safe_extract(archive: Path, destination: Path) -> List[str]:
    """Extract a tar.gz while refusing absolute paths, traversal and links."""
    destination = destination.resolve()
    names: List[str] = []
    with tarfile.open(archive, "r:gz") as handle:
        members = []
        for member in handle.getmembers():
            name = member.name.replace("\\", "/")
            if name.startswith("/") or name.startswith("../") or "/../" in name or name == "..":
                raise UpdateError("package_unsafe", f"更新包包含非法路径：{member.name}")
            if member.issym() or member.islnk():
                raise UpdateError("package_unsafe", f"更新包包含链接：{member.name}")
            if not (member.isfile() or member.isdir()):
                continue
            target = (destination / name).resolve()
            if destination not in target.parents and target != destination:
                raise UpdateError("package_unsafe", f"更新包越界：{member.name}")
            members.append(member)
            names.append(name)
        handle.extractall(destination, members=members)
    return names


# ---------------------------------------------------------------------- apply
def _updates_root(data_dir: str) -> Path:
    root = Path(data_dir or APP_ROOT) / "updates"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _backup_name(current: str) -> str:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    safe = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in current) or "unknown"
    return f"backup-{safe}-{stamp}"


def _prune_backups(root: Path) -> None:
    backups = sorted(
        (child for child in root.iterdir() if child.is_dir() and child.name.startswith("backup-")),
        key=lambda child: child.name,
    )
    for stale in backups[:-KEEP_BACKUPS]:
        shutil.rmtree(stale, ignore_errors=True)


def _install_backend(source: Path, app_root: Path, backup: Path) -> List[str]:
    replaced: List[str] = []
    for item in sorted(source.iterdir()):
        if not item.is_file():
            continue
        if item.suffix.lower() not in _BACKEND_SUFFIXES:
            continue
        target = app_root / item.name
        if target.exists():
            backup.mkdir(parents=True, exist_ok=True)
            shutil.copy2(target, backup / item.name)
        tmp = target.with_name(target.name + ".new")
        shutil.copy2(item, tmp)
        os.replace(tmp, target)
        replaced.append(item.name)
    # Drop stale bytecode so the fresh sources are always imported.
    for cache in app_root.rglob("__pycache__"):
        shutil.rmtree(cache, ignore_errors=True)
    return replaced


def _install_frontend(source: Path, app_root: Path, backup: Path) -> bool:
    static_src = source / "static"
    if not static_src.is_dir():
        raise UpdateError("package_invalid", "前端包缺少 static/ 目录")
    target = app_root / "static"
    staged = app_root / "static.new"
    shutil.rmtree(staged, ignore_errors=True)
    shutil.copytree(static_src, staged)
    saved = None
    try:
        if target.exists():
            backup.mkdir(parents=True, exist_ok=True)
            if (backup / "static").exists():
                shutil.rmtree(backup / "static", ignore_errors=True)
            saved = backup / "static"
            shutil.move(str(target), str(saved))
        shutil.move(str(staged), str(target))
    except Exception:
        shutil.rmtree(staged, ignore_errors=True)
        if saved is not None and saved.exists() and not target.exists():
            shutil.move(str(saved), str(target))
        raise
    return True


def apply_update(
    base_url: str,
    data_dir: str,
    *,
    restart: bool = True,
    notes_sink: Optional[List[str]] = None,
) -> Dict[str, Any]:
    if not _apply_lock.acquire(blocking=False):
        raise UpdateError("update_in_progress", "已有更新正在执行，请稍候再试")
    try:
        result = check_for_update(base_url)
        if not result["update_available"]:
            raise UpdateError("already_latest", f"当前已是最新版本 v{result['current']}")
        latest = result["latest"]
        if result.get("min_version"):
            current = result["current"]
            if compare_versions(current, result["min_version"]) < 0:
                raise UpdateError(
                    "update_requires_manual",
                    f"当前版本 v{current} 过旧，无法在线升级到 v{latest}",
                    "请先用服务器更新脚本替换到至少 v" + result["min_version"] + "。",
                )

        _apply_state.update({"running": True, "version": latest, "started_at": result["checked_at"]})
        updates_root = _updates_root(data_dir)
        work = Path(tempfile.mkdtemp(prefix="stage-", dir=str(updates_root)))
        try:
            archives: Dict[str, Path] = {}
            for key in _PACKAGE_KEYS:
                entry = result["packages"].get(key)
                if not entry:
                    raise UpdateError("manifest_invalid", f"更新清单缺少 {key} 包")
                archive = work / f"{key}.tar.gz"
                _download(entry["url"], archive, entry.get("sha256", ""), entry.get("size", 0))
                archives[key] = archive

            extracted: Dict[str, Path] = {}
            for key in _PACKAGE_KEYS:
                target = work / key
                target.mkdir(parents=True, exist_ok=True)
                _safe_extract(archives[key], target)
                extracted[key] = target

            backup = updates_root / _backup_name(result["current"])
            backup.mkdir(parents=True, exist_ok=True)
            replaced: List[str] = []
            frontend_done = False
            try:
                replaced = _install_backend(extracted["backend"], APP_ROOT, backup)
                frontend_done = _install_frontend(extracted["frontend"], APP_ROOT, backup)
            except Exception:
                # Roll the backend files back if the install fails halfway.
                for name in replaced:
                    saved = backup / name
                    if saved.is_file():
                        shutil.copy2(saved, APP_ROOT / name)
                if frontend_done and (backup / "static").is_dir():
                    shutil.rmtree(APP_ROOT / "static", ignore_errors=True)
                    shutil.move(str(backup / "static"), str(APP_ROOT / "static"))
                raise
            (backup / "update.json").write_text(
                json.dumps(
                    {
                        "from": result["current"],
                        "to": latest,
                        "at": datetime.now(timezone.utc).isoformat(),
                        "source": result["source"],
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            _prune_backups(updates_root)

            auto_restart = _can_auto_restart()
            should_restart = bool(restart and auto_restart)
            if should_restart:
                timer = threading.Timer(2.0, _restart_process)
                timer.daemon = True
                timer.start()

            payload = {
                "ok": True,
                "from": result["current"],
                "to": latest,
                "backup": str(backup),
                "replaced": replaced,
                "restarting": should_restart,
                "restart_required": bool(restart and not auto_restart),
                "source": result["source"],
                "notes": result.get("notes") or [],
            }
            if notes_sink is not None:
                notes_sink.extend(payload["notes"])
            return payload
        finally:
            shutil.rmtree(work, ignore_errors=True)
            _apply_state.update({"running": False, "version": "", "started_at": None})
    finally:
        _apply_lock.release()


def _restart_process() -> None:
    command = os.environ.get("WHALEASR_RESTART_CMD", "").strip()
    if command:
        try:
            subprocess.Popen(command, shell=True, close_fds=True)
        except Exception:
            pass
    # In Docker the compose restart policy brings the container back.
    os._exit(0)


def apply_state() -> Dict[str, Any]:
    return dict(_apply_state)
