#!/bin/sh
# Build only by default. Set PUSH=1 after confirming the Hub repository is private.
set -eu
cd "$(dirname "$0")/.."
IMAGE=${IMAGE:-jgostart/whale_asr}
BASE_IMAGE=${BASE_IMAGE:-debian:trixie}
for arch in amd64 arm64; do
  (cd run_dependence && CGO_ENABLED=0 GOOS=linux GOARCH="$arch" go build -trimpath -ldflags "-s -w" -o "bin/run_dependence-linux-$arch" .)
done
build_image() {
  docker buildx build --platform "$1" -f "$2" --build-arg "BASE_IMAGE=$BASE_IMAGE" -t "$IMAGE:$3" --load .
}
build_image linux/amd64 Dockerfile.avx2 avx2
build_image linux/amd64 Dockerfile.vulkan_avx2 avx2_vulkan
build_image linux/arm64 Dockerfile.avx2 arm64
if [ "${PUSH:-0}" = 1 ]; then
  for tag in avx2 avx2_vulkan arm64; do docker push "$IMAGE:$tag"; done
fi
