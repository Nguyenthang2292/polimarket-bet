# Headless Browser Profile EC2 Runbook

## Runtime Mounts

`src/live_trading/docs/runbook/scripts/deploy_headless.sh` creates and mounts these host paths by default:

| Purpose | Host path | Container path/env |
| --- | --- | --- |
| Cookie JSON fallback/debug artifacts | `$HEADLESS_APP_DIR/.cookies` | `/app/.cookies` |
| Grok persistent Chrome profile | `$HEADLESS_APP_DIR/browser-profiles/grok` | `GROK_PROFILE_DIR=/app/browser-profiles/grok` |
| Gemini persistent Chrome profile | `$HEADLESS_APP_DIR/browser-profiles/gemini` | `GEMINI_PROFILE_DIR=/app/browser-profiles/gemini` |

Defaults assume `HEADLESS_APP_DIR=$HOME/headless`. Override with:

```bash
HEADLESS_COOKIES_DIR=/opt/polimarket-bet/.cookies
HEADLESS_BROWSER_PROFILES_DIR=/opt/polimarket-bet/browser-profiles
HEADLESS_CONTAINER_COOKIES_DIR=/app/.cookies
HEADLESS_CONTAINER_BROWSER_PROFILES_DIR=/app/browser-profiles
```

The deploy script also sets:

```bash
GROK_COOKIE_PATH=/app/.cookies/grok.json
GEMINI_COOKIE_PATH=/app/.cookies/gemini.json
GROK_PROFILE_DIR=/app/browser-profiles/grok
GEMINI_PROFILE_DIR=/app/browser-profiles/gemini
```

Runtime code now uses headed Chrome plus persistent profiles by default in browser mode:

```bash
WEB_CLIENT_HEADLESS=false
GROK_PROFILE_DIR=browser-profiles/grok
GEMINI_PROFILE_DIR=browser-profiles/gemini
```

Inside `Dockerfile.headless`, those profile defaults are pinned to `/app/browser-profiles/grok` and `/app/browser-profiles/gemini`, and `DISPLAY=:99` is served by Xvfb. Override these env vars only when intentionally testing true headless mode or a different mounted profile path.

Browser profiles contain more secrets than cookie JSON exports. Keep host permissions restricted to the runtime user:

```bash
chmod 700 /opt/polimarket-bet/.cookies
chmod 700 /opt/polimarket-bet/browser-profiles
chmod 700 /opt/polimarket-bet/browser-profiles/grok
chmod 700 /opt/polimarket-bet/browser-profiles/gemini
```

Do not run the same Chrome profile from multiple processes or containers at the same time.

## Local Profile Creation

Use a dedicated local Chrome profile for each provider:

```bash
python tools/cookie_refresh.py --provider grok --chrome-login-only --profile-dir ".cookies/.chrome-real-grok"
python tools/cookie_refresh.py --provider gemini --chrome-login-only --profile-dir ".cookies/.chrome-real-gemini"
```

Complete login/verification in the opened browser. Close all Chrome windows using that profile before packaging.

Before archiving, remove Chrome lock files from the copied profile:

```bash
rm -f .cookies/.chrome-real-grok/SingletonLock .cookies/.chrome-real-grok/SingletonCookie .cookies/.chrome-real-grok/SingletonSocket
rm -f .cookies/.chrome-real-gemini/SingletonLock .cookies/.chrome-real-gemini/SingletonCookie .cookies/.chrome-real-gemini/SingletonSocket
```

Package and upload the full profile directories, not only `.cookies/grok.json` or `.cookies/gemini.json`:

```bash
tar -C .cookies -czf grok-profile.tgz .chrome-real-grok
tar -C .cookies -czf gemini-profile.tgz .chrome-real-gemini
scp grok-profile.tgz ec2-user@HOST:/opt/polimarket-bet/
scp gemini-profile.tgz ec2-user@HOST:/opt/polimarket-bet/
```

On EC2:

```bash
mkdir -p /opt/polimarket-bet/browser-profiles/grok /opt/polimarket-bet/browser-profiles/gemini
tar -C /opt/polimarket-bet/browser-profiles/grok --strip-components=1 -xzf /opt/polimarket-bet/grok-profile.tgz
tar -C /opt/polimarket-bet/browser-profiles/gemini --strip-components=1 -xzf /opt/polimarket-bet/gemini-profile.tgz
chmod -R go-rwx /opt/polimarket-bet/browser-profiles
```

Cookie JSON uploads remain useful as fallback/debug artifacts, but production browser mode should use persistent profiles.

## Manual Reauth On EC2

When startup/runtime detects Cloudflare, CAPTCHA, login wall, or session expiry:

1. Disable the affected provider web path or stop the container to avoid repeated login attempts.
2. Open the EC2 virtual display with `xpra`, VNC/noVNC, or an SSH tunnel to the display service available on the host.
3. Launch Chrome with the mounted provider profile and solve verification/login manually.
4. Close Chrome cleanly.
5. Remove stale `SingletonLock`, `SingletonCookie`, and `SingletonSocket` files if Chrome did not close cleanly.
6. Restart the service or trigger provider reset after reauth is complete.

Do not retry indefinitely when Cloudflare/security verification appears. Treat it as manual operator intervention.
