#!/bin/sh
# Publish dist/releases to an instance's /releases directory.
#
#   scripts/publish_release.sh root@124.223.200.162:/opt/whale_ASR/data/releases [key]
#
# With no key, ssh/scp use the default agent/config.
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
TARGET=${1:?usage: publish_release.sh user@host:/path/to/releases [key]}
KEY=${2:-${SSH_KEY:-}}
SRC=${RELEASE_DIR:-"$ROOT/dist/releases"}

if [ ! -f "$SRC/latest.json" ]; then
  echo "missing $SRC/latest.json; run scripts/make_release.py first" >&2
  exit 1
fi

if [ -n "$KEY" ]; then
  set -- -i "$KEY"
else
  set --
fi

# shellcheck disable=SC2086
scp "$@" "$SRC/latest.json" "$SRC"/whaleasr-*.tar.gz "${TARGET%/}/"
echo "published $(basename "$SRC") to ${TARGET%/}"
