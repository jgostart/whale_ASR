#!/bin/sh
# Rebuild and restart a Docker deployment from the current checkout.
#
#   sh scripts/update-server.sh [/opt/whale_ASR]
#
# Keeps two rollback points: the previous compose image (tagged before-<ts>) and
# a tarball of the source tree under /opt/whale_ASR-backups/<ts>/.
set -eu

APP_DIR=${1:-/opt/whale_ASR}
BACKUP_ROOT=${BACKUP_ROOT:-/opt/whale_ASR-backups}
COMPOSE_FILE=${COMPOSE_FILE:-docker-compose.deploy.yml}
STAMP=$(date +%Y%m%d-%H%M%S)

cd "$APP_DIR"

if docker image inspect whaleasr:uv >/dev/null 2>&1; then
  docker tag whaleasr:uv "whaleasr:before-$STAMP"
fi

mkdir -p "$BACKUP_ROOT/$STAMP"
tar -czf "$BACKUP_ROOT/$STAMP/source.tar.gz" \
  --exclude=./data \
  --exclude=./outputs \
  --exclude=./.git \
  --exclude=./whale_ASR_web/.venv \
  --exclude=./whale_ASR_web/__pycache__ \
  --exclude=./whale_ASR_web/frontend/node_modules \
  --exclude=./whale_ASR_web/storage \
  --exclude=./whale_ASR_web/*.db \
  --exclude=./whale_ASR_web/settings.json \
  .
echo "source backup: $BACKUP_ROOT/$STAMP/source.tar.gz"

docker compose -f "$COMPOSE_FILE" build
docker compose -f "$COMPOSE_FILE" up -d
docker image prune -f >/dev/null 2>&1 || true

echo "updated; previous image: whaleasr:before-$STAMP"
