# Agent Runbook: noVNC Login — Grok

Use this runbook when a Grok session has expired on EC2 and needs to be re-logged-in.
Typical symptoms: `GrokCaptchaError`, `CloudflareChallenge`, or a Telegram alert
`enrichment.web_client_action_required` with provider `grok`.

**Important:** Do not use local Chrome cookies to fix Grok on EC2. Cloudflare
clearance is tied to the browser/device/IP/runtime. You must log in directly on EC2 via noVNC.

---

## Step 0: Load SSH config

```bash
source .env
EC2_USER="${EC2_USER:-ec2-user}"
EC2_TARGET="$EC2_USER@$EC2_HOST"
APP_DIR="${HEADLESS_APP_DIR:-/home/ec2-user/headless}"
```

Current EC2 target:

```text
Region: eu-west-1 (Europe/Ireland)
EC2_HOST=108.130.196.143
EC2_USER=ec2-user
EC2_SSH_KEY=C:\Users\Admin\.ssh\codex-headless-eic
HEADLESS_APP_DIR=/home/ec2-user/headless
```

---

## Step 1: Build headless-vnc image (if missing)

Check first — if the image already exists, skip the build step:

```bash
ssh -i "$EC2_SSH_KEY" "$EC2_TARGET" "docker image inspect headless-vnc:latest >/dev/null 2>&1 && echo EXISTS || echo MISSING"
```

If the result is `MISSING`, build the image:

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

---

## Step 2: Stop production container and start noVNC for Grok

The production container must be stopped to release the lock on the Grok browser profile.

```bash
ssh -i "$EC2_SSH_KEY" "$EC2_TARGET" "cd '$APP_DIR' && bash -s" <<'REMOTE'
set -eu
docker rm -f headless-vnc >/dev/null 2>&1 || true
docker stop headless >/dev/null 2>&1 || true
mkdir -p .cookies browser-profiles/grok browser-profiles/gemini
find browser-profiles/grok \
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

Confirm the container is running:

```bash
ssh -i "$EC2_SSH_KEY" "$EC2_TARGET" "docker ps --filter name=headless-vnc --format '{{.Status}}'"
```

Expected: `Up X seconds`

---

## Step 3: Open SSH tunnel and log in

Open a tunnel from local:

```bash
ssh -f -N -L 127.0.0.1:6080:127.0.0.1:6080 -i "$EC2_SSH_KEY" "$EC2_TARGET"
```

Open this URL in your local browser:

```
http://127.0.0.1:6080/vnc.html?host=127.0.0.1&port=6080&autoconnect=1&resize=scale
```

**[PAUSE — MANUAL ACTION REQUIRED]**

Inside the noVNC window:

1. Log into Grok at `https://grok.com/`
2. Complete any Cloudflare verification if prompted
3. Wait until the Grok UI is fully usable (you can type prompts and there is no CAPTCHA)
4. After finishing, proceed to Step 4

---

## Step 4: Cleanup after successful login

```bash
ssh -i "$EC2_SSH_KEY" "$EC2_TARGET" "cd '$APP_DIR' && bash -s" <<'REMOTE'
set -eu
docker rm -f headless-vnc >/dev/null 2>&1 || true
find browser-profiles/grok browser-profiles/gemini \
  \( -name "SingletonLock" -o -name "SingletonCookie" -o -name "SingletonSocket" \) -delete
chmod -R go-rwx .cookies browser-profiles
REMOTE
```

After this step, the EC2 profile directory is the source of truth:

- `browser-profiles/grok` — Grok session has been refreshed

---

## Step 5: Restart production container

```bash
src/live_trading/docs/runbook/scripts/agent-deploy.sh fast-deploy
```

Or if you only need to restart (no source changes):

```bash
ssh -i "$EC2_SSH_KEY" "$EC2_TARGET" "docker restart headless"
```

---

## Step 6: Verify

Check the production container status:

```bash
ssh -i "$EC2_SSH_KEY" "$EC2_TARGET" "docker ps --filter name=headless --format '{{.Status}}'"
```

Check logs for no auth errors:

```bash
ssh -i "$EC2_SSH_KEY" "$EC2_TARGET" \
  "docker logs --tail 50 headless 2>&1 | grep -iE 'captcha|cloudflare|login|auth|error|started|grok_web'"
```

Expected after successful login:

- `live_headless_starting` with `use_headless_grok=True`
- No `GrokCaptchaError`, `CloudflareChallenge`, or `auth_failed`

---

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| noVNC white screen or cannot connect | Tunnel not open or container not ready | Wait 5–10s, check `docker ps headless-vnc` |
| Grok CAPTCHA still appears after restart | Login not completed or profile lock not released | Repeat from Step 2, ensure Grok UI is fully usable before Step 4 |
| `SingletonLock` error | Old container didn't release profile | Run the Step 4 cleanup then Step 5 again |
| `Xvfb failed to start` | Display conflict | SSH in and run `rm -f /tmp/.X99-lock /tmp/.X11-unix/X99`, then restart container |
| `headless-vnc image not found` | `headless:latest` not deployed | Run full deploy (Step 4A in main runbook) first |
