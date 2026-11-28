#!/usr/bin/env python3
"""Build the frontend and package a WhaleASR release.

Output (default ``dist/releases``)::

    whaleasr-backend-<version>.tar.gz
    whaleasr-web-<version>.tar.gz
    latest.json

The manifest is what the web UI's "check for updates" card fetches; publish the
three files to a directory served as ``/releases`` (or any static web server)
and point ``UPDATE_BASE_URL`` there.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tarfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "whale_ASR_web"
VERSION_FILE = WEB / "version.json"


def read_version() -> str:
    data = json.loads(VERSION_FILE.read_text(encoding="utf-8"))
    version = str(data.get("version") or "").strip()
    if not version:
        raise SystemExit("version.json is missing a version")
    return version


def build_frontend() -> None:
    npm = shutil.which("npm") or shutil.which("npm.cmd")
    if not npm:
        raise SystemExit("npm not found; run `npm run build` in whale_ASR_web/frontend first")
    print("[release] building frontend ...")
    subprocess.run([npm, "run", "build"], cwd=str(ROOT / "whale_ASR_web" / "frontend"), check=True)


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 256), b""):
            digest.update(chunk)
    return digest.hexdigest()


def add_file(archive: tarfile.TarFile, path: Path, arcname: str) -> None:
    info = archive.gettarinfo(str(path), arcname)
    info.uid = 0
    info.gid = 0
    info.uname = "root"
    info.gname = "root"
    info.mtime = int(path.stat().st_mtime)
    with path.open("rb") as handle:
        archive.addfile(info, handle)


def make_web_package(out_dir: Path, version: str) -> Path:
    static = WEB / "static"
    if not (static / "index.html").is_file():
        raise SystemExit(f"missing built frontend: {static / 'index.html'}")
    target = out_dir / f"whaleasr-web-{version}.tar.gz"
    with tarfile.open(target, "w:gz", compresslevel=6) as archive:
        for path in sorted(static.rglob("*")):
            if path.is_file():
                add_file(archive, path, "static/" + path.relative_to(static).as_posix())
    return target


def make_backend_package(out_dir: Path, version: str) -> Path:
    target = out_dir / f"whaleasr-backend-{version}.tar.gz"
    files = sorted(WEB.glob("*.py")) + [VERSION_FILE]
    with tarfile.open(target, "w:gz", compresslevel=6) as archive:
        for path in files:
            add_file(archive, path, path.name)
    return target


def release_notes(version: str) -> list[str]:
    notes_file = ROOT / "docs" / "releases" / f"{version}.md"
    notes: list[str] = []
    if notes_file.is_file():
        for line in notes_file.read_text(encoding="utf-8").splitlines():
            text = line.strip()
            if text.startswith(("- ", "* ")):
                notes.append(text[2:].strip())
    return notes or [f"WhaleASR v{version}"]


def main() -> int:
    parser = argparse.ArgumentParser(description="Package a WhaleASR release")
    parser.add_argument("--version", default="", help="override version.json")
    parser.add_argument("--out", default=str(ROOT / "dist" / "releases"))
    parser.add_argument("--no-build", action="store_true", help="reuse the existing static/ build")
    args = parser.parse_args()

    version = args.version.strip() or read_version()
    if not args.no_build:
        build_frontend()

    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    for stale in out_dir.glob("whaleasr-*.tar.gz"):
        stale.unlink()

    web = make_web_package(out_dir, version)
    backend = make_backend_package(out_dir, version)

    manifest = {
        "version": version,
        "channel": "stable",
        "released_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "notes": release_notes(version),
        "packages": {
            "backend": {
                "url": backend.name,
                "sha256": sha256_of(backend),
                "size": backend.stat().st_size,
            },
            "frontend": {
                "url": web.name,
                "sha256": sha256_of(web),
                "size": web.stat().st_size,
            },
        },
    }
    (out_dir / "latest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    print(f"[release] version : {version}")
    print(f"[release] web     : {web} ({web.stat().st_size} bytes)")
    print(f"[release] backend : {backend} ({backend.stat().st_size} bytes)")
    print(f"[release] manifest: {out_dir / 'latest.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
