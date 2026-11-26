"""Storage browsing, deletion and retention enforcement."""

from __future__ import annotations

import re
import shutil
import time
from pathlib import Path
from typing import Dict, List, Optional, Set

from config import MEDIA_EXTS, TEXT_EXTS
from sysinfo import human_size

DATE_RE = re.compile(r"^\d{8}$")
_AUDIO_SIDECAR_RE = re.compile(r"^(.*)\.audio\.[a-z0-9]+$", re.IGNORECASE)


def file_kind(name: str) -> str:
    suffix = Path(name).suffix.lower()
    if suffix in MEDIA_EXTS:
        return "media"
    if suffix in TEXT_EXTS:
        return "text"
    return "other"


def _group_key(name: str) -> str:
    match = _AUDIO_SIDECAR_RE.match(name)
    if match:
        return match.group(1).lower()
    return Path(name).stem.lower()


def _safe(base: Path, date: str, name: Optional[str] = None) -> Path:
    if not DATE_RE.match(date or ""):
        raise ValueError("非法日期目录")
    root = base.resolve()
    target = (root / date / name) if name else (root / date)
    resolved = target.resolve()
    if resolved != root and root not in resolved.parents:
        raise ValueError("非法路径")
    return resolved


def scan(root: Path) -> Dict[str, object]:
    root.mkdir(parents=True, exist_ok=True)
    days: List[Dict[str, object]] = []
    total = 0
    file_count = 0
    for day in sorted(root.iterdir()):
        if not day.is_dir() or not DATE_RE.match(day.name):
            continue
        files: List[Dict[str, object]] = []
        day_total = 0
        for item in sorted(day.iterdir(), key=lambda p: p.name.lower()):
            if not item.is_file():
                continue
            try:
                stat = item.stat()
            except OSError:
                continue
            size = stat.st_size
            day_total += size
            total += size
            file_count += 1
            files.append(
                {
                    "name": item.name,
                    "size": size,
                    "size_human": human_size(size),
                    "mtime": stat.st_mtime,
                    "kind": file_kind(item.name),
                    "group": _group_key(item.name),
                }
            )
        if files:
            days.append(
                {
                    "date": day.name,
                    "files": files,
                    "size": day_total,
                    "size_human": human_size(day_total),
                }
            )
    return {
        "root": str(root),
        "total_bytes": total,
        "total_human": human_size(total),
        "file_count": file_count,
        "day_count": len(days),
        "days": days,
    }


def usage(root: Path) -> Dict[str, object]:
    data = scan(root)
    return {
        "root": data["root"],
        "total_bytes": data["total_bytes"],
        "total_human": data["total_human"],
        "file_count": data["file_count"],
        "day_count": data["day_count"],
    }


def delete_file(root: Path, date: str, name: str) -> Dict[str, object]:
    target = _safe(root, date, name)
    if not target.is_file():
        raise FileNotFoundError(name)
    size = target.stat().st_size
    target.unlink()
    _prune_day(root, date)
    return {"deleted": name, "freed": size, "freed_human": human_size(size)}


def delete_day(root: Path, date: str) -> Dict[str, object]:
    target = _safe(root, date)
    if not target.is_dir():
        raise FileNotFoundError(date)
    size = sum(item.stat().st_size for item in target.iterdir() if item.is_file())
    count = sum(1 for item in target.iterdir() if item.is_file())
    shutil.rmtree(target)
    return {
        "deleted_day": date,
        "files": count,
        "freed": size,
        "freed_human": human_size(size),
    }


def _prune_day(root: Path, date: str) -> None:
    try:
        day = root / date
        if day.is_dir() and not any(day.iterdir()):
            day.rmdir()
    except OSError:
        pass


def cleanup(
    root: Path,
    keep_text: bool,
    max_bytes: int = 0,
    max_age_hours: int = 0,
    dry_run: bool = False,
    now: Optional[float] = None,
) -> Dict[str, object]:
    """Delete oldest task groups until under the quota / age limit.

    ``keep_text=True`` means only audio/video files are removed; .srt/.txt/.json
    are kept.  Every file group is keyed by its base name so that
    ``lecture.mp4``, ``lecture.audio.wav`` and ``lecture.srt`` are treated as one.
    """
    now = now or time.time()
    data = scan(root)
    groups: Dict[tuple, Dict[str, object]] = {}
    for day in data["days"]:
        for item in day["files"]:
            key = (day["date"], item["group"])
            group = groups.setdefault(
                key,
                {"date": day["date"], "base": item["group"], "files": [], "mtime": 0.0},
            )
            group["files"].append(item)  # type: ignore[union-attr]
            group["mtime"] = max(float(group["mtime"]), float(item["mtime"]))  # type: ignore[arg-type]

    ordered = sorted(groups.values(), key=lambda g: float(g["mtime"]))  # type: ignore[arg-type]
    selected: Set[Path] = set()
    selected_entries: List[Dict[str, object]] = []
    current = int(data["total_bytes"])

    def select(group: Dict[str, object]) -> int:
        nonlocal current
        freed = 0
        for item in group["files"]:  # type: ignore[union-attr]
            path = root / str(group["date"]) / str(item["name"])
            if path in selected:
                continue
            if keep_text and item["kind"] != "media":
                continue
            selected.add(path)
            selected_entries.append(
                {
                    "date": group["date"],
                    "name": item["name"],
                    "size": item["size"],
                    "kind": item["kind"],
                }
            )
            freed += int(item["size"])
        current -= freed
        return freed

    if max_age_hours and max_age_hours > 0:
        cutoff = now - max_age_hours * 3600
        for group in ordered:
            if float(group["mtime"]) < cutoff:
                select(group)

    if max_bytes and max_bytes > 0:
        for group in ordered:
            if current <= max_bytes:
                break
            select(group)

    freed = sum(int(entry["size"]) for entry in selected_entries)
    if not dry_run:
        for path in selected:
            try:
                path.unlink()
            except OSError:
                pass
        for date in {str(entry["date"]) for entry in selected_entries}:
            _prune_day(root, date)

    after = max(0, current) if not dry_run else int(data["total_bytes"]) - freed
    return {
        "ok": True,
        "dry_run": dry_run,
        "before_bytes": int(data["total_bytes"]),
        "before_human": human_size(int(data["total_bytes"])),
        "after_bytes": after,
        "after_human": human_size(after),
        "freed_bytes": freed,
        "freed_human": human_size(freed),
        "deleted": selected_entries,
        "deleted_count": len(selected_entries),
        "keep_text": keep_text,
        "max_bytes": max_bytes,
        "max_age_hours": max_age_hours,
        "over_limit": bool(max_bytes and max_bytes > 0 and after > max_bytes),
    }


def enforce(root: Path, keep_text: bool, max_bytes: int, max_age_hours: int) -> Dict[str, object]:
    if not max_bytes and not max_age_hours:
        return {"ok": True, "skipped": True}
    return cleanup(root, keep_text, max_bytes, max_age_hours, dry_run=False)
