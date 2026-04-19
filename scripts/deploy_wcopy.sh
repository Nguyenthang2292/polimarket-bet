#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${WCOPY_APP_DIR:-$HOME/wcopy}"
ARCHIVE_PATH="${1:-$APP_DIR/wcopy.tar.gz}"
ENV_FILE="${WCOPY_ENV_FILE:-$APP_DIR/.env}"
CONTAINER_NAME="${WCOPY_CONTAINER_NAME:-wcopy}"
IMAGE_TAG="${WCOPY_IMAGE_TAG:-wcopy:latest}"
STARTUP_TIMEOUT_SEC="${WCOPY_STARTUP_TIMEOUT_SEC:-30}"
previous_image=""

if ! command -v docker >/dev/null 2>&1; then
  echo "[deploy] docker command not found" >&2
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

echo "[deploy] loading image archive: $ARCHIVE_PATH"
docker load -i "$ARCHIVE_PATH" >/tmp/wcopy-docker-load.log

if docker ps -a --format '{{.Names}}' | grep -Fxq "$CONTAINER_NAME"; then
  previous_image="$(docker inspect -f '{{.Config.Image}}' "$CONTAINER_NAME" 2>/dev/null || true)"
  echo "[deploy] stopping previous container: $CONTAINER_NAME"
  docker stop "$CONTAINER_NAME" >/dev/null 2>&1 || true
  docker rm "$CONTAINER_NAME" >/dev/null 2>&1 || true
fi

echo "[deploy] starting container: $CONTAINER_NAME"
docker run -d \
  --name "$CONTAINER_NAME" \
  --restart unless-stopped \
  --env-file "$ENV_FILE" \
  "$IMAGE_TAG" >/tmp/wcopy-container-id.txt

container_id="$(cat /tmp/wcopy-container-id.txt)"
deadline=$(( $(date +%s) + STARTUP_TIMEOUT_SEC ))

while true; do
  running="$(docker inspect -f '{{.State.Running}}' "$CONTAINER_NAME" 2>/dev/null || echo false)"
  if [[ "$running" == "true" ]]; then
    break
  fi
  if [[ $(date +%s) -ge $deadline ]]; then
    echo "[deploy] container failed to reach running state within ${STARTUP_TIMEOUT_SEC}s" >&2
    docker logs --tail 200 "$CONTAINER_NAME" >&2 || true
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
if [[ -n "$previous_image" ]]; then
  echo "[deploy] previous_image=$previous_image"
fi

docker image prune -f >/dev/null 2>&1 || true
