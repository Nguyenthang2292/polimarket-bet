# Agent Runbook: Grok Cookie Refresh & EC2 Deploy

Workflow for refreshing the Grok browser session and deploying
`src/live_trading/headless.py` to the live EC2 host.

## Current Production Control Path

The current production deployment is the Hermes/systemd deployment under
`/opt/polimarket-bet`, not the legacy Docker-only flow under
`/home/ec2-user/headless`.

Key invariants:

- Hermes is the only process that polls Telegram `getUpdates`.
- `live_trading` must not create a `TelegramCommandListener` or register slash
  commands.
- Live runtime control is exposed locally through
  `/run/polimarket/live-trading-control.sock`.
- Operator commands use Hermes `/live ...` commands, for example `/live status`,
  `/live scan_now`, `/live provider_reset grok`, `/live prefilter off`,
  `/live take_profit on`, and `/live order_cap 250`.
- `/live status` must be a fast Unix-socket status call and must not fetch
  balance; use `/live balance` for the slower account check.
- The live-control Unix server runs in a dedicated thread so deep scan work does
  not starve Hermes control requests.
- `live_trading` may still send outbound Telegram notifications, but inbound
  command handling belongs to Hermes.

Use `src/hermes_orchestrator/docs/runbook/2026-05-09-hermes-ec2-deploy-runbook.md`
for EC2 systemd deploys, EBS resize, full browser/ML dependency install, and
`btc-auto.service` startup.

## Automation Shortcuts

Repeated deploy steps are automated in `scripts/agent_runbook_deploy.py`, with
Windows and Bash wrappers in the same directory:

```powershell
.\src\live_trading\docs\runbook\scripts\agent-deploy.ps1 config
.\src\live_trading\docs\runbook\scripts\agent-deploy.ps1 full-rebuild
.\src\live_trading\docs\runbook\scripts\agent-deploy.ps1 post-deploy-check
```

```bash
src/live_trading/docs/runbook/scripts/agent-deploy.sh config
src/live_trading/docs/runbook/scripts/agent-deploy.sh full-rebuild
src/live_trading/docs/runbook/scripts/agent-deploy.sh post-deploy-check
```

Available actions: `config`, `sync-source`, `build-vnc`, `start-vnc`,
`open-vnc-tunnel`, `stop-vnc`, `fast-deploy`, `full-rebuild`, `verify`,
`smoke-grok`, `smoke-gemini`, `smoke-cleanup`, `prod-log-check`, `smoke-all`,
and `post-deploy-check`.

By default the script fetches the EC2 public IP from boto3 using the instance ID
and region below. Use `--skip-ec2-lookup` only when you intentionally want to use
`EC2_HOST` from `.env` or `--host`.

Gemini is API-only in the current production setup. Do not use noVNC, browser
cookies, or `GeminiWebClient` for Gemini unless the code is intentionally changed
back to browser mode. Configure Gemini with one of these EC2 `.env` variables:

- `GEMINI_API_KEYS`
- `GEMINI_TEXT_API_KEYS`
- `GEMINI_TEXT_API_KEY`

Comma-separated Gemini keys are supported. Runtime code splits them with
`RotatingGeminiClient.from_key_string(...)`; manual smoke scripts must not pass a
comma-separated string directly to `GeminiTextClient`.

## Prerequisites

- Live EC2 target: `eu-west-1`, instance `i-02b4718158f58e25d`,
  current public IP `34.244.51.84` as of 2026-05-09. Fetch the IP dynamically
  before deploying.
- SSH user: `ec2-user`.
- Current systemd app directory: `/opt/polimarket-bet`.
- Legacy Docker/noVNC app directory, only for old Grok browser-session tooling:
  `/home/ec2-user/headless`.
- Live trading must run from the Europe EC2 host. Do not deploy live Polymarket
  order placement to the old Asia EC2 target because order placement is
  geoblocked there.
- EC2 `.env` must include all Polymarket credentials, Grok credentials, and one
  Gemini API key variable listed above.
- Current Gemini production mode requires `USE_HEADLESS_GEMINI=false`.
- Current Grok production mode requires `USE_HEADLESS_GROK=true`.
- noVNC is for Grok only and must be bound to `127.0.0.1` on EC2, exposed only
  through SSH local port forwarding.
- The repo source, including `src/` and `tools/`, must be synced to
  `/home/ec2-user/headless`; `deploy_headless.sh` deploys the Docker image but
  does not sync the repo.

## Step 0: Load Deploy Config

Dynamically fetch the EC2 host IP using AWS credentials and boto3 instead of
using a hardcoded IP address. This ensures the config always reflects the current
EC2 instance state.

### Prerequisites for Step 0

- AWS credentials configured (via `~/.aws/credentials`, `AWS_*` env vars, or IAM role)
- boto3 installed: `pip install boto3`
- EC2 instance ID: `i-02b4718158f58e25d` (eu-west-1 region)
- EC2 region: `eu-west-1`

### 0A: Bash (Linux/macOS)

```bash
# Set fixed variables
EC2_INSTANCE_ID="i-02b4718158f58e25d"
EC2_REGION="eu-west-1"
EC2_USER="${EC2_USER:-ec2-user}"
APP_DIR="${HEADLESS_APP_DIR:-/home/ec2-user/headless}"

# Fetch EC2 host IP using boto3
EC2_HOST=$(python3 << 'PYSCRIPT'
import boto3
import sys

instance_id = "i-02b4718158f58e25d"
region = "eu-west-1"

try:
    ec2 = boto3.client("ec2", region_name=region)
    response = ec2.describe_instances(InstanceIds=[instance_id])
    
    if not response["Reservations"]:
        print(f"Error: Instance {instance_id} not found in {region}", file=sys.stderr)
        sys.exit(1)
    
    instance = response["Reservations"][0]["Instances"][0]
    state = instance["State"]["Name"]
    
    if state != "running":
        print(f"Error: Instance {instance_id} is {state}, not running", file=sys.stderr)
        sys.exit(1)
    
    public_ip = instance.get("PublicIpAddress")
    if not public_ip:
        print(f"Error: Instance {instance_id} has no public IP", file=sys.stderr)
        sys.exit(1)
    
    print(public_ip)
except Exception as e:
    print(f"Error: {e}", file=sys.stderr)
    sys.exit(1)
PYSCRIPT
)

if [ -z "$EC2_HOST" ]; then
    echo "Failed to fetch EC2 host IP. Check AWS credentials and instance status."
    exit 1
fi

EC2_TARGET="$EC2_USER@$EC2_HOST"

echo "EC2_HOST=$EC2_HOST"
echo "EC2_TARGET=$EC2_TARGET"
echo "APP_DIR=$APP_DIR"
```

### 0B: PowerShell (Windows)

```powershell
# Set fixed variables
$EC2_INSTANCE_ID = "i-02b4718158f58e25d"
$EC2_REGION = "eu-west-1"
$EC2_USER = $env:EC2_USER -or "ec2-user"
$APP_DIR = $env:HEADLESS_APP_DIR -or "/home/ec2-user/headless"

# Fetch EC2 host IP using boto3
$EC2_HOST = python3 -c @"
import boto3
import sys

instance_id = '$EC2_INSTANCE_ID'
region = '$EC2_REGION'

try:
    ec2 = boto3.client('ec2', region_name=region)
    response = ec2.describe_instances(InstanceIds=[instance_id])
    
    if not response['Reservations']:
        print(f'Error: Instance {instance_id} not found in {region}', file=sys.stderr)
        sys.exit(1)
    
    instance = response['Reservations'][0]['Instances'][0]
    state = instance['State']['Name']
    
    if state != 'running':
        print(f'Error: Instance {instance_id} is {state}, not running', file=sys.stderr)
        sys.exit(1)
    
    public_ip = instance.get('PublicIpAddress')
    if not public_ip:
        print(f'Error: Instance {instance_id} has no public IP', file=sys.stderr)
        sys.exit(1)
    
    print(public_ip)
except Exception as e:
    print(f'Error: {e}', file=sys.stderr)
    sys.exit(1)
"@

if ([string]::IsNullOrEmpty($EC2_HOST)) {
    Write-Error "Failed to fetch EC2 host IP. Check AWS credentials and instance status."
    exit 1
}

$EC2_TARGET = "$EC2_USER@$EC2_HOST"

# EC2 SSH key
$EC2_SSH_KEY = "C:\Users\Admin\.ssh\wcopy_eic"

Write-Host "EC2_HOST=$EC2_HOST"
Write-Host "EC2_TARGET=$EC2_TARGET"
Write-Host "APP_DIR=$APP_DIR"
Write-Host "EC2_SSH_KEY=$EC2_SSH_KEY"
```

### 0C: Verify Configuration

After running the appropriate script above, verify the variables are set:

**Bash:**

```bash
echo "Host: $EC2_HOST"
echo "Target: $EC2_TARGET"
echo "App directory: $APP_DIR"
```

**PowerShell:**

```powershell
Write-Host "Host: $EC2_HOST"
Write-Host "Target: $EC2_TARGET"
Write-Host "App directory: $APP_DIR"
Write-Host "SSH key: $EC2_SSH_KEY"
```

## Step 1: Grok noVNC Login

Skip this entire step for Gemini. Gemini uses the API directly.

Grok login must be refreshed inside a browser running on the EC2 host. Local
Chrome/Playwright cookies can pass local checks but still fail on EC2 because
Cloudflare clearance is bound to browser, device, IP, and runtime fingerprints.

### 1A: Build the Grok noVNC debug image

Run this only if `headless-vnc:latest` does not exist or the base image changed.

```bash
ssh -i "$EC2_SSH_KEY" "$EC2_TARGET" "cd '$APP_DIR' && bash -s" <<'REMOTE'
set -eu
cat > Dockerfile.grok-vnc <<'EOF'
FROM headless:latest
USER root
RUN apt-get update && apt-get install -y --no-install-recommends \
    fluxbox novnc websockify x11vnc \
  && rm -rf /var/lib/apt/lists/*
RUN printf '%s\n' \
  '#!/bin/bash' \
  'set -e' \
  'export DISPLAY="${DISPLAY:-:99}"' \
  'display_num="${DISPLAY#:}"' \
  'rm -f "/tmp/.X${display_num}-lock" "/tmp/.X11-unix/X${display_num}"' \
  'Xvfb "$DISPLAY" -screen 0 1280x800x24 -nolisten tcp -ac >/tmp/xvfb.log 2>&1 &' \
  'xvfb_pid="$!"' \
  'for _ in $(seq 1 50); do' \
  '  if [ -S "/tmp/.X11-unix/X${display_num}" ]; then break; fi' \
  '  if ! kill -0 "$xvfb_pid" 2>/dev/null; then cat /tmp/xvfb.log >&2; exit 1; fi' \
  '  sleep 0.1' \
  'done' \
  'fluxbox >/tmp/fluxbox.log 2>&1 &' \
  'python - <<PY >/tmp/open-grok.log 2>&1 &' \
  'import os, time' \
  'from playwright.sync_api import sync_playwright' \
  'profile = "/app/browser-profiles/grok"' \
  'os.makedirs(profile, exist_ok=True)' \
  'time.sleep(2)' \
  'args = ["--no-sandbox", "--disable-dev-shm-usage", "--disable-blink-features=AutomationControlled"]' \
  'with sync_playwright() as p:' \
  '    context = p.chromium.launch_persistent_context(profile, headless=False, args=args, viewport={"width": 1280, "height": 800})' \
  '    page = context.pages[0] if context.pages else context.new_page()' \
  '    try:' \
  '        page.goto("https://grok.com/", wait_until="domcontentloaded", timeout=60000)' \
  '    except Exception as exc:' \
  '        print(f"initial navigation failed: {exc}", flush=True)' \
  '    while True:' \
  '        time.sleep(3600)' \
  'PY' \
  'x11vnc -display "$DISPLAY" -forever -shared -nopw -listen 127.0.0.1 >/tmp/x11vnc.log 2>&1 &' \
  'websockify --web=/usr/share/novnc/ 6080 127.0.0.1:5900' \
  > /app/vnc-entrypoint.sh
RUN chmod +x /app/vnc-entrypoint.sh
ENTRYPOINT ["/app/vnc-entrypoint.sh"]
EOF
docker build -f Dockerfile.grok-vnc -t headless-vnc:latest .
REMOTE
```

### 1B: Start Grok noVNC

```bash
ssh -i "$EC2_SSH_KEY" "$EC2_TARGET" "cd '$APP_DIR' && bash -s" <<'REMOTE'
set -eu
docker rm -f headless-vnc >/dev/null 2>&1 || true
docker stop headless >/dev/null 2>&1 || true
mkdir -p .cookies browser-profiles/grok
find browser-profiles/grok \
  \( -name "SingletonLock" -o -name "SingletonCookie" -o -name "SingletonSocket" \) -delete
docker run -d --name headless-vnc --restart no \
  --mount type=bind,source="$PWD/.cookies",target=/app/.cookies \
  --mount type=bind,source="$PWD/browser-profiles/grok",target=/app/browser-profiles/grok \
  -p 127.0.0.1:6080:6080 \
  headless-vnc:latest
REMOTE
```

The production `headless` container must remain stopped while noVNC owns the
Grok profile.

### 1C: Open noVNC Through SSH Tunnel

```bash
ssh -f -N -L 127.0.0.1:6080:127.0.0.1:6080 -i "$EC2_SSH_KEY" "$EC2_TARGET"
```

Open:

```text
http://127.0.0.1:6080/vnc.html?host=127.0.0.1&port=6080&autoconnect=1&resize=scale
```

Complete Grok login and Cloudflare verification. Wait until the normal Grok UI
is usable.

### 1D: Stop noVNC and Release Profile Locks

```bash
ssh -i "$EC2_SSH_KEY" "$EC2_TARGET" "cd '$APP_DIR' && bash -s" <<'REMOTE'
set -eu
docker rm -f headless-vnc >/dev/null 2>&1 || true
find browser-profiles/grok \
  \( -name "SingletonLock" -o -name "SingletonCookie" -o -name "SingletonSocket" \) -delete
chmod -R go-rwx .cookies browser-profiles/grok
REMOTE
```

After this step, `/home/ec2-user/headless/browser-profiles/grok` is the Grok
session source of truth.

## Step 2: Deploy

Choose the deploy path by what changed.

| What changed? | Deploy path |
|---|---|
| Only `src/` Python files or `control_config.yaml` | Fast code deploy |
| `requirements-headless.txt`, `Dockerfile.headless`, or entrypoint | Full rebuild |

### 2A: Fast Code Deploy

Use this when only source code or `control_config.yaml` changed:

```bash
src/live_trading/docs/runbook/scripts/agent-deploy.sh fast-deploy
```

On Windows:

```powershell
.\src\live_trading\docs\runbook\scripts\agent-deploy.ps1 fast-deploy
```

### 2B: Full Rebuild

Use this when image dependencies changed:

```bash
src/live_trading/docs/runbook/scripts/agent-deploy.sh full-rebuild
```

On Windows:

```powershell
.\src\live_trading\docs\runbook\scripts\agent-deploy.ps1 full-rebuild
```

`src/` is bind-mounted from EC2 by `deploy_headless.sh`; it is not baked into the
image. Make sure the EC2 source tree is synced before restart.

## Step 3: Verify Container Startup

```bash
ssh -i "$EC2_SSH_KEY" "$EC2_TARGET" "docker ps --filter name=headless --format '{{.Names}} {{.Status}} {{.Image}}'"
ssh -i "$EC2_SSH_KEY" "$EC2_TARGET" "docker inspect -f 'restart={{.HostConfig.RestartPolicy.Name}} image={{.Image}} started={{.State.StartedAt}}' headless"
```

Expected:

- `headless` is `Up`.
- Restart policy is `unless-stopped`.
- The image ID matches the intended deploy.

Check startup logs:

```bash
ssh -i "$EC2_SSH_KEY" "$EC2_TARGET" \
  "docker logs --tail 120 headless 2>&1 | grep -iE 'live_headless_starting|captcha|cloudflare|auth_failed|API_KEY_INVALID|ImportError|ModuleNotFoundError|Traceback|error' || true"
```

Expected:

- `live_headless_starting` shows `use_headless_grok=True`.
- `live_headless_starting` shows `use_headless_gemini=False`.
- No `GrokCaptchaError`, `CloudflareChallenge`, `auth_failed`,
  `API_KEY_INVALID`, `ImportError`, `ModuleNotFoundError`, or `Traceback`.

## Step 4: Smoke Tests

### 4A: Grok Web Smoke

Run from the EC2 host repo checkout, not via `docker exec`, because `tools/` is
not baked into the image. Stop the production container while this smoke owns the
Grok persistent profile; the trap starts it again before the SSH session exits.

```bash
ssh -i "$EC2_SSH_KEY" "$EC2_TARGET" "cd '$APP_DIR' && bash -s" <<'REMOTE'
set -eu
APP_DIR="${APP_DIR:-$PWD}"
source .env
export DISPLAY=:99
was_running="$(docker inspect -f '{{.State.Running}}' headless 2>/dev/null || echo false)"
if [ "$was_running" = "true" ]; then
  docker stop headless >/dev/null
fi
trap 'find browser-profiles/grok \( -name "SingletonLock" -o -name "SingletonCookie" -o -name "SingletonSocket" \) -delete 2>/dev/null || true; if [ "$was_running" = "true" ]; then docker start headless >/dev/null || true; fi' EXIT
find browser-profiles/grok \
  \( -name "SingletonLock" -o -name "SingletonCookie" -o -name "SingletonSocket" \) -delete 2>/dev/null || true
python tools/headless_web_smoke.py \
  --provider grok \
  --profile-dir "$APP_DIR/browser-profiles/grok" \
  --headed \
  --timeout-sec 180 \
  --cleanup-every 1 \
  --keep-last 1
REMOTE
```

Expected:

- Exit code `0`.
- Latest `logs/headless_web_smoke_grok_*.json` has `"status": "ok"`.
- `response_chars > 0`; prefer `> 100`.
- Response is market-specific analysis, not auth/CAPTCHA text, generic UI text,
  or a prompt echo.

### 4B: Gemini API Smoke

Run inside the production container so the smoke uses the exact EC2 `.env` loaded
by `headless`:

```bash
ssh -i "$EC2_SSH_KEY" "$EC2_TARGET" "docker exec -i -w /app headless python - <<'PY'
import asyncio
import os

from src.enrichment.gemini_text_client import GeminiTextClient
from src.enrichment.rotating_gemini_client import RotatingGeminiClient

raw = (
    os.getenv('GEMINI_API_KEYS')
    or os.getenv('GEMINI_TEXT_API_KEYS')
    or os.getenv('GEMINI_TEXT_API_KEY')
    or ''
)
keys = [key.strip() for key in raw.split(',') if key.strip()]
if not keys:
    raise SystemExit('Gemini API key env var is empty')

client = (
    RotatingGeminiClient.from_key_string(raw, model=os.getenv('GEMINI_TEXT_MODEL', 'auto'))
    if len(keys) > 1
    else GeminiTextClient(api_key=keys[0], model=os.getenv('GEMINI_TEXT_MODEL', 'auto'))
)

async def main() -> None:
    text = await client.complete_with_search('Return exactly: GEMINI_API_OK')
    print(f'gemini_key_count={len(keys)}')
    print(f'gemini_response_chars={len(text)}')
    print('gemini_response_preview=' + ' '.join(text.strip().split())[:100])

asyncio.run(main())
PY"
```

Expected:

- Exit code `0`.
- `gemini_key_count` is the expected number of configured keys.
- `gemini_response_preview` contains `GEMINI_API_OK`.
- No `API_KEY_INVALID`.

### 4C: Grok Dialog Cleanup Smoke

Gemini has no browser dialog in API mode, so cleanup smoke is Grok-only.
Stop the production container while this smoke owns the Grok persistent profile;
the trap starts it again before the SSH session exits.

```bash
ssh -i "$EC2_SSH_KEY" "$EC2_TARGET" "cd '$APP_DIR' && bash -s" <<'REMOTE'
set -eu
APP_DIR="${APP_DIR:-$PWD}"
source .env
export DISPLAY=:99
was_running="$(docker inspect -f '{{.State.Running}}' headless 2>/dev/null || echo false)"
if [ "$was_running" = "true" ]; then
  docker stop headless >/dev/null
fi
trap 'find browser-profiles/grok \( -name "SingletonLock" -o -name "SingletonCookie" -o -name "SingletonSocket" \) -delete 2>/dev/null || true; if [ "$was_running" = "true" ]; then docker start headless >/dev/null || true; fi' EXIT
find browser-profiles/grok \
  \( -name "SingletonLock" -o -name "SingletonCookie" -o -name "SingletonSocket" \) -delete 2>/dev/null || true
python tools/headless_web_smoke.py \
  --provider grok \
  --profile-dir "$APP_DIR/browser-profiles/grok" \
  --headed \
  --timeout-sec 180 \
  --cleanup-every 1 \
  --keep-last 1 \
  --delete-new-conversation
REMOTE
```

Expected:

- Exit code `0`.
- Latest Grok smoke JSON log contains `"status": "ok"`.
- `steps` contains `{"name": "delete_new_conversation", "status": "ok",
  "deleted": true}`.

### 4D: Production Log Check

After smoke tests and after one live scan, check logs:

```bash
ssh -i "$EC2_SSH_KEY" "$EC2_TARGET" \
  "docker logs --tail 500 headless 2>&1 | grep -iE 'invalid signal|extraction failed|grok_invalid_signal|Gemini extraction returned invalid|Grok extraction returned invalid|provider_circuit.opened_source|status.: .error|captcha|cloudflare|auth_failed|API_KEY_INVALID|ModuleNotFoundError|ImportError|Traceback' || true"
```

No matching lines should be present.

## Readiness Criteria

Production-ready means:

- SSH to the Europe EC2 target works.
- `headless` is `Up` with restart policy `unless-stopped`.
- `PAPER_MODE=false`.
- `USE_HEADLESS_GROK=true`.
- `USE_HEADLESS_GEMINI=false`.
- Grok web smoke passes using the EC2 Grok browser profile.
- Gemini API smoke passes using `GeminiTextClient` or `RotatingGeminiClient`.
- Grok dialog cleanup smoke passes.
- Logs contain no auth/CAPTCHA/Cloudflare/API key/import/traceback errors.
- `ExtractedSignal` format validation has no parse/range errors.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `GrokCaptchaError` on EC2 startup | Grok session expired, IP flagged, or local profile was moved to EC2 | Re-run Step 1 noVNC login directly on EC2, then redeploy/verify |
| Grok works locally but fails on EC2 | Cloudflare clearance is bound to local browser/device/IP | Do not upload local Grok session as the primary fix; login through noVNC on EC2 |
| `SingletonLock` errors | Grok profile is used by another Chrome process | Stop `headless-vnc`, stop stale Chrome, delete `browser-profiles/grok/Singleton*`, restart |
| `Xvfb failed to start` | Display conflict | Run `rm -f /tmp/.X99-lock /tmp/.X11-unix/X99` on EC2 and restart |
| Gemini returns `API_KEY_INVALID` | Invalid key, wrong env var, or manual smoke passed a comma-separated string to `GeminiTextClient` | Validate each key separately, set one of the supported Gemini key env vars, and use `RotatingGeminiClient.from_key_string()` for comma-separated keys |
| Gemini asks for login or emits `GeminiSessionExpiredError` | Gemini browser mode is enabled | Set `USE_HEADLESS_GEMINI=false`, deploy `.env`, restart, and run the Gemini API smoke |
| Telegram shows `enrichment.web_client_action_required` | Grok web client failed and fallback is intentionally blocked | Refresh Grok noVNC login or intentionally change Grok fallback config |
| Container exits immediately | Missing env vars or import failure | Check `.env`, `docker logs --tail 200 headless`, and image dependencies |
| Uptime increases but `Cycles started: 0` | `PAPER_MODE=true` or scan loop disabled before live scan starts | Set `PAPER_MODE=false`, redeploy, and verify summary after the first scan interval |

## Key EC2 `.env` Values

```bash
PAPER_MODE=false

# Grok uses EC2 browser/noVNC session.
USE_HEADLESS_GROK=true

# Gemini uses API directly. Keep browser mode disabled.
USE_HEADLESS_GEMINI=false

# Gemini API keys. Runtime checks GEMINI_API_KEYS, then GEMINI_TEXT_API_KEYS,
# then GEMINI_TEXT_API_KEY. Comma-separated keys are supported.
GEMINI_TEXT_API_KEY=key1,key2,key3
GEMINI_TEXT_MODEL=auto

# Grok browser paths, set by deploy script unless overridden.
GROK_COOKIE_PATH=/app/.cookies/grok.json
GROK_PROFILE_DIR=/app/browser-profiles/grok

# Display for Grok headed browser automation inside Xvfb.
WEB_CLIENT_HEADLESS=false
DISPLAY=:99

# Scan interval.
HEADLESS_SCAN_INTERVAL_SEC=600

# Keep fallback explicit; do not silently change data paths in live trading.
GROK_API_FALLBACK_ENABLED=false
```
