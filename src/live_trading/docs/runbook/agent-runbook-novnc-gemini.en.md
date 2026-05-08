# Agent Runbook: noVNC Login — Gemini

Use this runbook when a Gemini session has expired on EC2 and needs to be re-logged-in.
Typical symptoms: Telegram shows `Stage: bootstrap` with
`GeminiSessionExpiredError: gemini sign-in prompt detected`, or
`enrichment.web_client_action_required` with provider `gemini`.

**Important:** While Gemini cookies can sometimes be uploaded from local, the noVNC
path on EC2 is the most reliable. Do not overwrite the EC2 Gemini profile with a local profile
unless the noVNC flow fails.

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

## Step 2: Stop production container and start noVNC for Gemini

The production container must be stopped to release the lock on the Gemini browser profile.

```bash
ssh -i "$EC2_SSH_KEY" "$EC2_TARGET" "cd '$APP_DIR' && bash -s" <<'REMOTE'
set -eu
docker rm -f headless-vnc >/dev/null 2>&1 || true
docker stop headless >/dev/null 2>&1 || true
mkdir -p .cookies browser-profiles/grok browser-profiles/gemini
find browser-profiles/gemini \
  \( -name "SingletonLock" -o -name "SingletonCookie" -o -name "SingletonSocket" \) -delete
docker run -d --name headless-vnc --restart no \
  -e PROVIDER=gemini \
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

1. Log into Google account at `https://gemini.google.com/`
2. Complete the Google sign-in flow (including 2FA if applicable)
3. Wait until the Gemini prompt UI is fully usable (you can type a question and there is no sign-in prompt)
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

- `browser-profiles/gemini` — Gemini session has been refreshed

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

Check logs for auth errors:

```bash
ssh -i "$EC2_SSH_KEY" "$EC2_TARGET" \
  "docker logs --tail 50 headless 2>&1 | grep -iE 'captcha|login|auth|error|started|gemini_web|sign-in'"
```

Expected after successful login:

- `live_headless_starting` with `use_headless_gemini=True`
- No `GeminiSessionExpiredError`, `gemini sign-in prompt detected`, or `auth_failed`

---

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| noVNC white screen or cannot connect | Tunnel not open or container not ready | Wait 5–10 seconds, check `docker ps headless-vnc` |
| Gemini still asks for login after restart | Google session did not persist - profile was reset | Repeat from Step 2, ensure the Gemini prompt UI is fully usable before Step 4 |
| `GeminiSessionExpiredError` still appears | Profile lock was not removed before noVNC start | Repeat Step 2 (with `find ... -delete`), then log in again in Step 3 |
| `SingletonLock` error | Old container did not release the profile | Run the Step 4 cleanup, then Step 5 again |
| `Xvfb failed to start` | Display conflict | SSH in and run `rm -f /tmp/.X99-lock /tmp/.X11-unix/X99`, then restart the container |
| `headless-vnc image not found` | `headless:latest` has not been deployed | Run the full deploy (Step 4A in the main runbook) first |
