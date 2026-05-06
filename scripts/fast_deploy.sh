#!/usr/bin/env bash
# Fast code-only deploy: rsync src/ + control_config.yaml to EC2, then restart container.
# Use this when only Python source files or config changed (no Dockerfile/deps change).
# For Dockerfile or requirements-headless.txt changes, use the full deploy in Step 4A.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

ENV_FILE="${HEADLESS_ENV_FILE:-$ROOT_DIR/.env}"
if [[ ! -f "$ENV_FILE" ]]; then
  echo "[fast-deploy] env file not found: $ENV_FILE" >&2
  exit 1
fi

# shellcheck source=/dev/null
source "$ENV_FILE"
EC2_USER="${EC2_USER:-ec2-user}"
EC2_TARGET="$EC2_USER@$EC2_HOST"
APP_DIR="${HEADLESS_APP_DIR:-/home/ec2-user/headless}"
CONTAINER_NAME="${HEADLESS_CONTAINER_NAME:-headless}"

# Convert Windows-style key path (C:\...) to Unix path (/c/...) for Git Bash / MSYS2
if [[ "$EC2_SSH_KEY" =~ ^[A-Za-z]:\\ ]]; then
  drive="${EC2_SSH_KEY:0:1}"
  rest="${EC2_SSH_KEY:2}"
  EC2_SSH_KEY="/${drive,,}${rest//\\//}"
fi

if command -v rsync &>/dev/null; then
  echo "[fast-deploy] syncing src/ -> $EC2_TARGET:$APP_DIR/src/ (rsync)"
  rsync -av --delete -e "ssh -i \"$EC2_SSH_KEY\"" "$ROOT_DIR/src/" "$EC2_TARGET:$APP_DIR/src/"
  echo "[fast-deploy] syncing control_config.yaml"
  rsync -av -e "ssh -i \"$EC2_SSH_KEY\"" "$ROOT_DIR/control_config.yaml" "$EC2_TARGET:$APP_DIR/control_config.yaml"
else
  # rsync not available (Git Bash on Windows) — use tar + scp
  echo "[fast-deploy] rsync not found; falling back to tar+scp"
  ARCHIVE="/tmp/headless_deploy_$$.tar.gz"
  tar -czf "$ARCHIVE" -C "$ROOT_DIR" src/ control_config.yaml
  scp -i "$EC2_SSH_KEY" "$ARCHIVE" "$EC2_TARGET:/tmp/headless_deploy_$$.tar.gz"
  ssh -i "$EC2_SSH_KEY" "$EC2_TARGET" \
    "cd $APP_DIR && tar -xzf /tmp/headless_deploy_$$.tar.gz && rm /tmp/headless_deploy_$$.tar.gz"
  rm -f "$ARCHIVE"
  echo "[fast-deploy] sync complete"
fi

echo "[fast-deploy] restarting container: $CONTAINER_NAME"
ssh -i "$EC2_SSH_KEY" "$EC2_TARGET" "docker restart $CONTAINER_NAME"

echo "[fast-deploy] verifying..."
ssh -i "$EC2_SSH_KEY" "$EC2_TARGET" \
  "docker ps --filter name=$CONTAINER_NAME --format '{{.Names}} {{.Status}}'"

echo "[fast-deploy] done. Run Step 4B-4G in the runbook to verify."
