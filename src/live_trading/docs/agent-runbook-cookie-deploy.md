# Agent Runbook: Cookie Refresh & EC2 Deploy

Workflow for refreshing Grok/Gemini browser sessions and deploying to EC2.

Important: Grok login must be refreshed inside a browser running on the EC2 host.
Local Chrome/Playwright cookies or profiles can pass local verification but still fail
on EC2 with Cloudflare/CAPTCHA because the clearance is tied to browser, device, IP,
and runtime fingerprints. Use the noVNC-over-SSH flow below for Grok. Use the same
flow for Gemini when login persistence on EC2 must be maximally reliable.

## Prerequisites

- `.env` must contain: `EC2_HOST`, `EC2_USER` (default `ec2-user`), `EC2_SSH_KEY` (path to `.pem`), `HEADLESS_APP_DIR` (default `$HOME/headless`)
- Local machine has Chrome/Edge installed, only for fallback local cookie export
- `pip install playwright websocket-client` done locally
- `playwright install chromium` done locally
- SSH tunnel access to EC2. noVNC must be bound to `127.0.0.1` on EC2 and exposed
  only through SSH local port forwarding.

---

## Step 0: Load SSH/Deploy Config

Load this once before running any SSH/SCP command in the runbook:

```bash
source .env
EC2_USER="${EC2_USER:-ec2-user}"
EC2_TARGET="$EC2_USER@$EC2_HOST"
APP_DIR="${HEADLESS_APP_DIR:-$HOME/headless}"
```

---

## Step 1: EC2 noVNC Login (Required for Grok, Recommended for Gemini)

This is the authoritative login path for Grok. It creates the browser profile in the
same Linux/Xvfb/container environment that `headless.py` will use, so the session is
not invalidated by moving cookies from local Windows/macOS to EC2.

### 1A: Start a temporary noVNC browser container on EC2

If the debug image does not exist yet, build it from the deployed `headless:latest`
image:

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
  'python - <<PY >/tmp/open-provider.log 2>&1 &' \
  'import os, time' \
  'from playwright.sync_api import sync_playwright' \
  'provider = os.environ.get("PROVIDER", "grok")' \
  'url = "https://grok.com/" if provider == "grok" else "https://gemini.google.com/"' \
  'profile = f"/app/browser-profiles/{provider}"' \
  'os.makedirs(profile, exist_ok=True)' \
  'time.sleep(2)' \
  'args = ["--no-sandbox", "--disable-dev-shm-usage", "--disable-blink-features=AutomationControlled"]' \
  'with sync_playwright() as p:' \
  '    context = p.chromium.launch_persistent_context(profile, headless=False, args=args, viewport={"width": 1280, "height": 800})' \
  '    page = context.pages[0] if context.pages else context.new_page()' \
  '    try:' \
  '        page.goto(url, wait_until="domcontentloaded", timeout=60000)' \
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

Start noVNC for Grok:

```bash
ssh -i "$EC2_SSH_KEY" "$EC2_TARGET" "cd '$APP_DIR' && bash -s" <<'REMOTE'
set -eu
docker rm -f headless-vnc >/dev/null 2>&1 || true
# Stop the production container to release the browser profile lock.
# The profile cannot be shared between two Chrome processes.
docker stop headless >/dev/null 2>&1 || true
mkdir -p .cookies browser-profiles/grok browser-profiles/gemini
find browser-profiles/grok browser-profiles/gemini \
  \( -name "SingletonLock" -o -name "SingletonCookie" -o -name "SingletonSocket" \) -delete
docker run -d --name headless-vnc --restart no \
  -e PROVIDER=grok \
  --mount type=bind,source="$PWD/.cookies",target=/app/.cookies \
  --mount type=bind,source="$PWD/browser-profiles/grok",target=/app/browser-profiles/grok \
  --mount type=bind,source="$PWD/browser-profiles/gemini",target=/app/browser-profiles/gemini \
  -p 127.0.0.1:6080:6080 \
  headless-vnc:latest
REMOTE
```

For Gemini, run the same container with `-e PROVIDER=gemini` after finishing and
stopping the Grok noVNC session. This is optional when Gemini cookies are stable, but
recommended when the agent must guarantee persistence from the EC2 runtime instead of
trusting a local cookie export.

### 1B: Open noVNC through an SSH tunnel

Do not expose port 6080 publicly. Forward it over SSH:

```bash
ssh -f -N -L 127.0.0.1:6080:127.0.0.1:6080 -i "$EC2_SSH_KEY" "$EC2_TARGET"
```

Open this URL locally:

```text
http://127.0.0.1:6080/vnc.html?host=127.0.0.1&port=6080&autoconnect=1&resize=scale
```

Complete Grok login and Cloudflare verification in that browser. Wait until the
normal Grok UI is usable. For Gemini, complete Google/Gemini login in the same way
when using the persistence-first path.

### 1C: Stop noVNC and release profile locks

```bash
ssh -i "$EC2_SSH_KEY" "$EC2_TARGET" "cd '$APP_DIR' && bash -s" <<'REMOTE'
set -eu
docker rm -f headless-vnc >/dev/null 2>&1 || true
find browser-profiles/grok browser-profiles/gemini \
  \( -name "SingletonLock" -o -name "SingletonCookie" -o -name "SingletonSocket" \) -delete
chmod -R go-rwx .cookies browser-profiles
REMOTE
```

After this step, the EC2 profile directories are the source of truth:

- `browser-profiles/grok`
- `browser-profiles/gemini`
- `.cookies/grok.json` / `.cookies/gemini.json` if exported by tooling

Continue to Step 4 to restart the production `headless` container. Step 1 stops it
while noVNC owns the browser profile.

---

## Step 2: Local Login & Cookie Export (Fallback Only)

Use this for local development or as a fallback for providers that do not bind the
session to the EC2 runtime. Do not rely on this path to fix Grok Cloudflare/CAPTCHA
failures on EC2.

Run for each provider that needs refresh. The tool opens a real Chrome window for manual login.

### 2A: Browser profile + cookie export (fallback)

```bash
# Grok: open Chrome, complete login/Cloudflare, then press Enter
python tools/cookie_refresh.py --provider grok --engine chrome-cdp

# Gemini: same flow
python tools/cookie_refresh.py --provider gemini --engine chrome-cdp
```

Output: `.cookies/grok.json` and `.cookies/gemini.json` with Playwright storage_state format.

### 2B: Profile-only login (two-step fallback for tricky Cloudflare)

```bash
# Step 1: login without CDP (avoids bot detection)
python tools/cookie_refresh.py --provider grok --chrome-login-only --profile-dir ".cookies/.chrome-real-grok"
# Complete login, close Chrome

# Step 2: export cookies from that profile
python tools/cookie_refresh.py --provider grok --chrome-export-only --profile-dir ".cookies/.chrome-real-grok"
```

### 2C: Verify cookie file is valid

```bash
python -c "import json, sys; d=json.load(open('.cookies/grok.json')); print(f'cookies={len(d.get(\"cookies\",[]))}, origins={len(d.get(\"origins\",[]))}')"
python -c "import json, sys; d=json.load(open('.cookies/gemini.json')); print(f'cookies={len(d.get(\"cookies\",[]))}, origins={len(d.get(\"origins\",[]))}')"
```

Expected: `cookies=N` where N > 0. If N=0 or only `__cf` prefixed names, login was incomplete.

---

## Step 3: Upload Local Session to EC2 (Fallback Only)

Skip this step when Step 1 was used successfully. noVNC login creates the profile
directly on EC2, and uploading local cookies/profiles afterward can overwrite the
known-good EC2 session.

If this is a standalone upload run, load SSH config first:

```bash
source .env
EC2_USER="${EC2_USER:-ec2-user}"
EC2_TARGET="$EC2_USER@$EC2_HOST"
APP_DIR="${HEADLESS_APP_DIR:-$HOME/headless}"
```

### 3A: Upload cookie JSON files

```bash
# Direct SCP (built into cookie_refresh.py)
python tools/cookie_refresh.py --provider grok --chrome-export-only \
  --scp-target "$EC2_TARGET:$APP_DIR/.cookies/grok.json"

python tools/cookie_refresh.py --provider gemini --chrome-export-only \
  --scp-target "$EC2_TARGET:$APP_DIR/.cookies/gemini.json"
```

Or manual SCP if cookies are already exported:

```bash
scp -i "$EC2_SSH_KEY" .cookies/grok.json "$EC2_TARGET:$APP_DIR/.cookies/grok.json"
scp -i "$EC2_SSH_KEY" .cookies/gemini.json "$EC2_TARGET:$APP_DIR/.cookies/gemini.json"
ssh -i "$EC2_SSH_KEY" "$EC2_TARGET" "chmod 600 $APP_DIR/.cookies/grok.json $APP_DIR/.cookies/gemini.json"
```

### 3B: Upload browser profile directories (for persistent profile mode)

For Grok, prefer Step 1 and create the profile directly on EC2 instead of uploading a
local profile. Uploading a local Grok profile is a fallback only and may still produce
`GrokCaptchaError` after deployment. For Gemini, uploading can work, but the noVNC
EC2 login path is still the safer persistence-first option.

```bash
# Clean lock files first
rm -f .cookies/.chrome-real-grok/SingletonLock .cookies/.chrome-real-grok/SingletonCookie .cookies/.chrome-real-grok/SingletonSocket
rm -f .cookies/.chrome-real-gemini/SingletonLock .cookies/.chrome-real-gemini/SingletonCookie .cookies/.chrome-real-gemini/SingletonSocket

# Package
tar -C .cookies -czf grok-profile.tgz .chrome-real-grok
tar -C .cookies -czf gemini-profile.tgz .chrome-real-gemini

# Upload
scp -i "$EC2_SSH_KEY" grok-profile.tgz "$EC2_TARGET:$APP_DIR/"
scp -i "$EC2_SSH_KEY" gemini-profile.tgz "$EC2_TARGET:$APP_DIR/"

# Extract on EC2
ssh -i "$EC2_SSH_KEY" "$EC2_TARGET" "APP_DIR='$APP_DIR' bash -s" <<'REMOTE'
set -eu
mkdir -p "$APP_DIR/browser-profiles/grok" "$APP_DIR/browser-profiles/gemini"
tar -C "$APP_DIR/browser-profiles/grok" --strip-components=1 -xzf "$APP_DIR/grok-profile.tgz"
tar -C "$APP_DIR/browser-profiles/gemini" --strip-components=1 -xzf "$APP_DIR/gemini-profile.tgz"
chmod -R go-rwx "$APP_DIR/browser-profiles"
rm -f "$APP_DIR/grok-profile.tgz" "$APP_DIR/gemini-profile.tgz"
REMOTE
```

---

## Step 4: Redeploy & Verify

### 4A: Rebuild and deploy Docker image

```bash
# Build locally
docker build -f Dockerfile.headless -t headless:latest .
docker save headless:latest | gzip > headless.tar.gz

# Upload image
scp -i "$EC2_SSH_KEY" headless.tar.gz "$EC2_TARGET:$APP_DIR/headless.tar.gz"

# Deploy on EC2 (stops old container, loads new image, starts fresh)
ssh -i "$EC2_SSH_KEY" "$EC2_TARGET" "bash $APP_DIR/deploy_headless.sh"
```

### 4B: Verify container is running

```bash
ssh -i "$EC2_SSH_KEY" "$EC2_TARGET" "docker ps --filter name=headless --format '{{.Status}}'"
```

Expected: `Up X seconds` or similar.

### 4C: Check startup logs for auth errors

```bash
ssh -i "$EC2_SSH_KEY" "$EC2_TARGET" "docker logs --tail 50 headless 2>&1 | grep -iE 'captcha|cloudflare|login|auth|error|started|grok_web|gemini_web'"
```

Success indicators:

- `live_headless_starting` with `use_headless_grok=True` / `use_headless_gemini=True`
- No `GrokCaptchaError`, `CloudflareChallenge`, or `auth_failed` lines

### 4D: Run smoke test on EC2 (optional, thorough verification)

`tools/` is not included in the Docker image (`Dockerfile.headless` only copies `src/`).
Run the smoke test from the host where the repo is cloned, not via `docker exec`:

```bash
ssh -i "$EC2_SSH_KEY" "$EC2_TARGET" "cd '$APP_DIR' && bash -s" <<'REMOTE'
source .env
export DISPLAY=:99
python tools/headless_web_smoke.py --provider grok --headed --timeout-sec 120
python tools/headless_web_smoke.py --provider gemini --headed --timeout-sec 120
REMOTE
```

Check the log output for `"status": "ok"` and `response_chars > 0`.

---

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `cookies=0` after export | Login incomplete or Cloudflare not solved during fallback local export | Retry Step 2B profile-only local login, or use Step 1 noVNC on EC2 |
| `GrokCaptchaError` on EC2 startup | Session expired, IP flagged, or local cookie/profile was moved to EC2 | Re-run Step 1 noVNC login directly on EC2, then Step 4 verify |
| Grok works locally but fails on EC2 | Cloudflare clearance is bound to local browser/device/IP | Do not upload local Grok session as the primary fix; login through noVNC on EC2 |
| Gemini repeatedly asks for login on EC2 | Google session did not persist across runtime/profile move | Use the same noVNC EC2 login path with `PROVIDER=gemini` |
| Container exits immediately | Missing env vars | Check `.env` on EC2 has all `POLYMARKET_*` keys and `USE_HEADLESS_GROK=true` |
| `SingletonLock` errors | Profile used by another process | Kill stale Chrome, remove lock files, re-upload |
| `Xvfb failed to start` | Display conflict | SSH and run `rm -f /tmp/.X99-lock /tmp/.X11-unix/X99` then restart |

## Key Env Vars on EC2 `.env`

```bash
# Toggle browser mode (both required for web client)
USE_HEADLESS_GROK=true
USE_HEADLESS_GEMINI=true

# Paths (set by deploy script, usually no override needed)
GROK_COOKIE_PATH=/app/.cookies/grok.json
GEMINI_COOKIE_PATH=/app/.cookies/gemini.json
GROK_PROFILE_DIR=/app/browser-profiles/grok
GEMINI_PROFILE_DIR=/app/browser-profiles/gemini

# Display (Dockerfile default)
WEB_CLIENT_HEADLESS=false
DISPLAY=:99

# Scan interval (default 10 min, min 5 min)
HEADLESS_SCAN_INTERVAL_SEC=600

# API fallback (optional, needs API keys)
GROK_API_FALLBACK_ENABLED=false
GEMINI_API_FALLBACK_ENABLED=false
```
