#!/usr/bin/env python3
"""Manual entry point for the built-in updater.

The web UI uses the same code through ``updater.py``; this CLI is handy on a
server where you would rather not click through the browser::

    python3 scripts/self_update.py --source http://192.168.2.22:12888/releases --check
    python3 scripts/self_update.py --source http://192.168.2.22:12888/releases --apply
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "whale_ASR_web"
sys.path.insert(0, str(WEB))

import updater  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Check or apply a WhaleASR update")
    parser.add_argument("--source", default=os.environ.get("UPDATE_BASE_URL", ""))
    parser.add_argument("--data-dir", default=os.environ.get("BASE_DIR", str(WEB)))
    parser.add_argument("--check", action="store_true", help="only print the check result")
    parser.add_argument("--apply", action="store_true", help="download, verify and install")
    parser.add_argument("--no-restart", action="store_true", help="do not restart after applying")
    args = parser.parse_args()

    if not args.source:
        print("missing --source (or UPDATE_BASE_URL)", file=sys.stderr)
        return 2
    try:
        if args.apply:
            result = updater.apply_update(args.source, args.data_dir, restart=not args.no_restart)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        result = updater.check_for_update(args.source)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except updater.UpdateError as exc:
        print(json.dumps({"error": exc.code, "message": exc.message, "hint": exc.hint}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    sys.exit(main())
