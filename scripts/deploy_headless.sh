#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${HEADLESS_APP_DIR:-$HOME/headless}"
ARCHIVE_PATH="${1:-$APP_DIR/headless.tar.gz}"
ENV_FILE="${HEADLESS_ENV_FILE:-$APP_DIR/.env}"
CONTAINER_NAME="${HEADLESS_CONTAINER_NAME:-headless}"
IMAGE_TAG="${HEADLESS_IMAGE_TAG:-headless:latest}"
STARTUP_TIMEOUT_SEC="${HEADLESS_STARTUP_TIMEOUT_SEC:-30}"

if ! command -v docker >/dev/null 2>&1; then
  echo "[deploy] docker not found" >&2
  exit 1
fi

if [[ ! -f "$ENV_FILE" ]]; then
  echo "[deploy] env file not found: $ENV_FILE" >&2
  exit 1
fi

if [[ ! -f "$ARCHIVE_PATH" ]]; then
  echo "[deploy] image archive not found: $ARCHIVE_PATH" >&2
  exit 1
fi

mkdir -p "$APP_DIR"

previous_image_id="$(docker inspect -f '{{.Image}}' "$CONTAINER_NAME" 2>/dev/null || true)"
echo "[deploy] loading image archive: $ARCHIVE_PATH"
docker load -i "$ARCHIVE_PATH" >/tmp/headless-docker-load.log

if docker ps -a --format '{{.Names}}' | grep -Fxq "$CONTAINER_NAME"; then
  docker stop "$CONTAINER_NAME" >/dev/null 2>&1 || true
  docker rm "$CONTAINER_NAME" >/dev/null 2>&1 || true
fi

echo "[deploy] starting container: $CONTAINER_NAME"
docker run -d \
  --name "$CONTAINER_NAME" \
  --restart unless-stopped \
  --env-file "$ENV_FILE" \
  --log-opt max-size=10m \
  --log-opt max-file=3 \
  "$IMAGE_TAG" >/tmp/headless-container-id.txt

container_id="$(cat /tmp/headless-container-id.txt)"
deadline=$(( $(date +%s) + STARTUP_TIMEOUT_SEC ))

while true; do
  running="$(docker inspect -f '{{.State.Running}}' "$CONTAINER_NAME" 2>/dev/null || echo false)"
  if [[ "$running" == "true" ]]; then
    break
  fi
  if [[ $(date +%s) -ge $deadline ]]; then
    echo "[deploy] startup timeout after ${STARTUP_TIMEOUT_SEC}s" >&2
    docker logs --tail 200 "$CONTAINER_NAME" >&2 || true
    docker rm -f "$CONTAINER_NAME" >/dev/null 2>&1 || true

    if [[ -n "$previous_image_id" ]]; then
      echo "[deploy] rolling back to previous image: $previous_image_id" >&2
      docker run -d \
        --name "$CONTAINER_NAME" \
        --restart unless-stopped \
        --env-file "$ENV_FILE" \
        --log-opt max-size=10m \
        --log-opt max-file=3 \
        "$previous_image_id" >/dev/null
    fi
    exit 1
  fi
  sleep 1
done

image_id="$(docker inspect -f '{{.Image}}' "$CONTAINER_NAME")"
started_at="$(docker inspect -f '{{.State.StartedAt}}' "$CONTAINER_NAME")"
echo "[deploy] success"
echo "[deploy] container_id=$container_id"
echo "[deploy] image_id=$image_id"
echo "[deploy] started_at=$started_at"

docker image prune -f >/dev/null 2>&1 || true
