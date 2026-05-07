#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${HEADLESS_APP_DIR:-$HOME/headless}"
ARCHIVE_PATH="${1:-$APP_DIR/headless.tar.gz}"
ENV_FILE="${HEADLESS_ENV_FILE:-$APP_DIR/.env}"
CONTAINER_NAME="${HEADLESS_CONTAINER_NAME:-headless}"
IMAGE_TAG="${HEADLESS_IMAGE_TAG:-headless:latest}"
STARTUP_TIMEOUT_SEC="${HEADLESS_STARTUP_TIMEOUT_SEC:-30}"
HOST_COOKIES_DIR="${HEADLESS_COOKIES_DIR:-$APP_DIR/.cookies}"
HOST_BROWSER_PROFILES_DIR="${HEADLESS_BROWSER_PROFILES_DIR:-$APP_DIR/browser-profiles}"
HOST_SRC_DIR="${HEADLESS_SRC_DIR:-$APP_DIR/src}"
HOST_CONTROL_CONFIG="${HEADLESS_CONTROL_CONFIG:-$APP_DIR/control_config.yaml}"
CONTAINER_COOKIES_DIR="${HEADLESS_CONTAINER_COOKIES_DIR:-/app/.cookies}"
CONTAINER_BROWSER_PROFILES_DIR="${HEADLESS_CONTAINER_BROWSER_PROFILES_DIR:-/app/browser-profiles}"
CONTAINER_SRC_DIR="${HEADLESS_CONTAINER_SRC_DIR:-/app/src}"
CONTAINER_CONTROL_CONFIG="${HEADLESS_CONTAINER_CONTROL_CONFIG:-/app/control_config.yaml}"
GROK_PROFILE_DIR="${GROK_PROFILE_DIR:-$CONTAINER_BROWSER_PROFILES_DIR/grok}"
GEMINI_PROFILE_DIR="${GEMINI_PROFILE_DIR:-$CONTAINER_BROWSER_PROFILES_DIR/gemini}"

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

if [[ ! -d "$HOST_SRC_DIR" ]]; then
  echo "[deploy] src directory not found: $HOST_SRC_DIR" >&2
  exit 1
fi

if [[ ! -f "$HOST_CONTROL_CONFIG" ]]; then
  echo "[deploy] control config not found: $HOST_CONTROL_CONFIG" >&2
  exit 1
fi

mkdir -p \
  "$APP_DIR" \
  "$HOST_COOKIES_DIR" \
  "$HOST_BROWSER_PROFILES_DIR/grok" \
  "$HOST_BROWSER_PROFILES_DIR/gemini"
chmod 700 "$HOST_COOKIES_DIR" "$HOST_BROWSER_PROFILES_DIR" "$HOST_BROWSER_PROFILES_DIR/grok" "$HOST_BROWSER_PROFILES_DIR/gemini" 2>/dev/null || true
find "$HOST_BROWSER_PROFILES_DIR/grok" "$HOST_BROWSER_PROFILES_DIR/gemini" \
  \( -name "SingletonLock" -o -name "SingletonCookie" -o -name "SingletonSocket" \) -delete 2>/dev/null || true

docker_run_headless() {
  local image="$1"
  local output_path="$2"
  docker run -d \
    --name "$CONTAINER_NAME" \
    --restart unless-stopped \
    --env-file "$ENV_FILE" \
    --env "GROK_COOKIE_PATH=$CONTAINER_COOKIES_DIR/grok.json" \
    --env "GEMINI_COOKIE_PATH=$CONTAINER_COOKIES_DIR/gemini.json" \
    --env "GROK_PROFILE_DIR=$GROK_PROFILE_DIR" \
    --env "GEMINI_PROFILE_DIR=$GEMINI_PROFILE_DIR" \
    --mount "type=bind,source=$HOST_COOKIES_DIR,target=$CONTAINER_COOKIES_DIR" \
    --mount "type=bind,source=$HOST_BROWSER_PROFILES_DIR/grok,target=$GROK_PROFILE_DIR" \
    --mount "type=bind,source=$HOST_BROWSER_PROFILES_DIR/gemini,target=$GEMINI_PROFILE_DIR" \
    --mount "type=bind,source=$HOST_SRC_DIR,target=$CONTAINER_SRC_DIR,readonly" \
    --mount "type=bind,source=$HOST_CONTROL_CONFIG,target=$CONTAINER_CONTROL_CONFIG,readonly" \
    --log-opt max-size=10m \
    --log-opt max-file=3 \
    "$image" >"$output_path"
}

previous_image_id="$(docker inspect -f '{{.Image}}' "$CONTAINER_NAME" 2>/dev/null || true)"
echo "[deploy] loading image archive: $ARCHIVE_PATH"
docker load -i "$ARCHIVE_PATH" >/tmp/headless-docker-load.log

if docker ps -a --format '{{.Names}}' | grep -Fxq "$CONTAINER_NAME"; then
  docker stop "$CONTAINER_NAME" >/dev/null 2>&1 || true
  docker rm "$CONTAINER_NAME" >/dev/null 2>&1 || true
fi

echo "[deploy] starting container: $CONTAINER_NAME"
echo "[deploy] cookies mount: $HOST_COOKIES_DIR -> $CONTAINER_COOKIES_DIR"
echo "[deploy] grok profile mount: $HOST_BROWSER_PROFILES_DIR/grok -> $GROK_PROFILE_DIR"
echo "[deploy] gemini profile mount: $HOST_BROWSER_PROFILES_DIR/gemini -> $GEMINI_PROFILE_DIR"
echo "[deploy] src mount: $HOST_SRC_DIR -> $CONTAINER_SRC_DIR"
echo "[deploy] control config mount: $HOST_CONTROL_CONFIG -> $CONTAINER_CONTROL_CONFIG"
docker_run_headless "$IMAGE_TAG" /tmp/headless-container-id.txt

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
      docker_run_headless "$previous_image_id" /dev/null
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
