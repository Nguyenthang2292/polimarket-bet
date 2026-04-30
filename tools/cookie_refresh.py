"""Local cookie refresh utility for Grok/Gemini web sessions.

Usage examples:
    python tools/cookie_refresh.py --provider grok --engine chrome-cdp
    python tools/cookie_refresh.py --provider grok --install-obscura
    python tools/cookie_refresh.py --provider gemini --scp-target ec2-user@HOST:/opt/polimarket-bet/.cookies/gemini.json
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import shlex
import subprocess
import sys
import time
from urllib.parse import urlparse
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

PROVIDER_URLS: dict[str, str] = {
    "grok": "https://grok.com",
    "gemini": "https://gemini.google.com/app",
}
PROVIDER_COOKIE_DOMAINS: dict[str, tuple[str, ...]] = {
    "grok": ("grok.com",),
    # Gemini auth may use Google account cookies that are valid for gemini.google.com.
    "gemini": ("gemini.google.com", "google.com"),
}
PROVIDER_ORIGIN_HOSTS: dict[str, tuple[str, ...]] = {
    "grok": ("grok.com",),
    "gemini": ("gemini.google.com",),
}
OBSCURA_LATEST_RELEASE_API = "https://api.github.com/repos/h4ckf0r0day/obscura/releases/latest"


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Refresh web cookies for headless browser providers.")
    parser.add_argument(
        "--provider",
        required=True,
        choices=sorted(PROVIDER_URLS.keys()),
        help="Provider to open for manual login.",
    )
    parser.add_argument(
        "--output",
        default="",
        help="Optional cookie output path. Defaults to .cookies/{provider}.json",
    )
    parser.add_argument(
        "--scp-target",
        default="",
        help="Optional SCP target in user@host:/absolute/path.json format.",
    )
    parser.add_argument(
        "--engine",
        choices=("obscura", "chrome-cdp", "playwright-launch"),
        default="chrome-cdp",
        help="Browser engine flow. Defaults to real Chrome CDP + Playwright export.",
    )
    parser.add_argument(
        "--channel",
        default="chrome",
        help="Legacy playwright-launch browser channel. Use empty string for bundled chromium.",
    )
    parser.add_argument(
        "--profile-dir",
        default="",
        help="Browser profile directory. Defaults to .cookies/.chrome-cdp-profile-{provider} for chrome-cdp.",
    )
    parser.add_argument(
        "--cdp-url",
        default="",
        help=(
            "Attach to an already-running CDP endpoint, e.g. http://127.0.0.1:9222. "
            "For engine=obscura, this skips starting a local Obscura process."
        ),
    )
    parser.add_argument(
        "--obscura-path",
        default="",
        help="Path to obscura.exe. Also supports OBSCURA_PATH env var or PATH lookup.",
    )
    parser.add_argument(
        "--obscura-port",
        type=int,
        default=9222,
        help="Local Obscura CDP port when the tool starts Obscura itself.",
    )
    parser.add_argument(
        "--chrome-port",
        type=int,
        default=9222,
        help="Local Chrome CDP port when the tool starts Chrome itself.",
    )
    parser.add_argument(
        "--chrome-login-only",
        action="store_true",
        help="Open real Chrome without CDP for manual login, then exit without exporting cookies.",
    )
    parser.add_argument(
        "--chrome-export-only",
        action="store_true",
        help="Start Chrome CDP with the existing profile and export cookies without navigating to the provider URL.",
    )
    parser.add_argument(
        "--no-obscura-stealth",
        action="store_true",
        help="Do not pass --stealth when starting Obscura.",
    )
    parser.add_argument(
        "--no-open-devtools",
        action="store_true",
        help="Do not open the Chrome DevTools frontend for Obscura/CDP targets.",
    )
    parser.add_argument(
        "--install-obscura",
        action="store_true",
        help="Download the latest Windows Obscura release into .tools/obscura if no binary is found.",
    )
    return parser.parse_args()


def _resolve_output_path(provider: str, output_arg: str) -> Path:
    if output_arg.strip():
        return Path(output_arg).expanduser()
    return Path(".cookies") / f"{provider}.json"


def _resolve_profile_dir(provider: str, profile_arg: str) -> Path:
    if profile_arg.strip():
        return Path(profile_arg).expanduser()
    return Path(".cookies") / f".chrome-cdp-profile-{provider}"


def _resolve_playwright_profile_dir(provider: str, profile_arg: str) -> Path:
    if profile_arg.strip():
        return Path(profile_arg).expanduser()
    return Path(".cookies") / f".pw-profile-{provider}"


def _import_playwright() -> Any:
    try:
        from playwright.sync_api import sync_playwright  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "playwright is not installed. Install with `pip install playwright` "
            "and run `playwright install chromium`."
        ) from exc
    return sync_playwright


def _default_obscura_path() -> Path:
    return Path(".tools") / "obscura" / "obscura.exe"


def _find_obscura_binary(path_arg: str) -> Path | None:
    candidates: list[Path] = []
    if path_arg.strip():
        candidates.append(Path(path_arg).expanduser())
    env_path = os.environ.get("OBSCURA_PATH", "").strip()
    if env_path:
        candidates.append(Path(env_path).expanduser())

    for name in ("obscura", "obscura.exe"):
        found = shutil.which(name)
        if found:
            candidates.append(Path(found))

    candidates.append(_default_obscura_path())
    for path in candidates:
        if path.exists() and path.is_file():
            return path
    return None


def _download_obscura_windows() -> Path:
    target_dir = _default_obscura_path().parent
    target_dir.mkdir(parents=True, exist_ok=True)
    archive_path = target_dir / "obscura-x86_64-windows.zip"

    with urllib.request.urlopen(OBSCURA_LATEST_RELEASE_API, timeout=30) as response:
        release = json.loads(response.read().decode("utf-8"))

    asset_url = ""
    for asset in release.get("assets", []):
        name = str(asset.get("name", "")).lower()
        if name.endswith(".zip") and "windows" in name:
            asset_url = str(asset.get("browser_download_url", ""))
            break
    if not asset_url:
        raise RuntimeError("Could not find a Windows Obscura release asset.")

    print(f"[info] Downloading Obscura from {asset_url}")
    with urllib.request.urlopen(asset_url, timeout=120) as response:
        archive_path.write_bytes(response.read())

    with zipfile.ZipFile(archive_path) as archive:
        _safe_extract_zip(archive, target_dir)

    obscura_path = next(target_dir.rglob("obscura.exe"), None)
    if obscura_path is None:
        raise RuntimeError(f"Downloaded Obscura archive did not contain obscura.exe: {archive_path}")
    return obscura_path


def _safe_extract_zip(archive: zipfile.ZipFile, target_dir: Path) -> None:
    target_root = target_dir.resolve()
    for member in archive.infolist():
        member_path = target_root / member.filename
        resolved = member_path.resolve()
        if resolved != target_root and target_root not in resolved.parents:
            raise RuntimeError(f"Refusing to extract unsafe archive member: {member.filename}")
    archive.extractall(target_root)


def _find_chrome_binary() -> Path | None:
    env_path = os.environ.get("CHROME_PATH", "").strip()
    candidates: list[Path] = []
    if env_path:
        candidates.append(Path(env_path).expanduser())
    for name in ("chrome", "chrome.exe", "msedge", "msedge.exe"):
        found = shutil.which(name)
        if found:
            candidates.append(Path(found))

    program_files = os.environ.get("ProgramFiles", "")
    program_files_x86 = os.environ.get("ProgramFiles(x86)", "")
    local_app_data = os.environ.get("LocalAppData", "")
    for root, rel in (
        (program_files, "Google/Chrome/Application/chrome.exe"),
        (program_files_x86, "Google/Chrome/Application/chrome.exe"),
        (local_app_data, "Google/Chrome/Application/chrome.exe"),
        (program_files, "Microsoft/Edge/Application/msedge.exe"),
        (program_files_x86, "Microsoft/Edge/Application/msedge.exe"),
        (local_app_data, "Microsoft/Edge/Application/msedge.exe"),
    ):
        if root:
            candidates.append(Path(root) / rel)

    for path in candidates:
        if path.exists() and path.is_file():
            return path
    return None


def _ensure_obscura_binary(path_arg: str, *, install: bool) -> Path:
    found = _find_obscura_binary(path_arg)
    if found is not None:
        return found
    if install:
        return _download_obscura_windows()
    raise RuntimeError(
        "Obscura binary not found. Pass --obscura-path, set OBSCURA_PATH, put obscura.exe on PATH, "
        "or rerun with --install-obscura."
    )


def _write_storage_state(*, state: dict[str, Any], output_path: Path) -> tuple[int, int]:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = output_path.with_suffix(f"{output_path.suffix}.tmp")
    temp_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    temp_path.replace(output_path)
    cookies_count = len(state.get("cookies", []))
    origins_count = len(state.get("origins", []))
    return cookies_count, origins_count


def _chmod_owner_only(path: Path) -> None:
    if os.name == "nt":
        return
    try:
        path.chmod(0o600)
    except OSError as exc:
        print(f"[warn] Failed to chmod 600 on {path}: {exc}")


def _split_scp_target(target: str) -> tuple[str, str]:
    if ":" not in target:
        raise ValueError("SCP target must look like user@host:/absolute/path.json")
    host, remote_path = target.split(":", maxsplit=1)
    if not host.strip() or not remote_path.strip():
        raise ValueError("SCP target must include both host and remote path.")
    return host.strip(), remote_path.strip()


def _run_subprocess(cmd: list[str], *, fail_message: str) -> subprocess.CompletedProcess[str]:
    try:
        completed = subprocess.run(cmd, check=False, capture_output=True, text=True)
    except FileNotFoundError as exc:
        raise RuntimeError(f"{fail_message}: command not found ({cmd[0]}).") from exc
    if completed.returncode != 0:
        stderr = (completed.stderr or "").strip()
        stdout = (completed.stdout or "").strip()
        detail = stderr or stdout or f"exit code {completed.returncode}"
        raise RuntimeError(f"{fail_message}: {detail}")
    return completed


def _open_browser_url(url: str) -> None:
    browser_path = _find_chrome_binary()
    if browser_path is None:
        print(f"[warn] Could not find Chrome/Edge. Open this URL manually in Chrome: {url}")
        return
    subprocess.Popen([str(browser_path), url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _import_websocket_client() -> Any:
    try:
        import websocket  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "websocket-client is required for Obscura cookie capture. "
            "Install with `pip install websocket-client`."
        ) from exc
    return websocket


def _cdp_is_ready(endpoint: str) -> bool:
    url = endpoint.rstrip("/") + "/json/version"
    try:
        with urllib.request.urlopen(url, timeout=2) as response:
            return response.status == 200
    except Exception:
        return False


def _wait_for_cdp(endpoint: str, *, timeout_sec: float = 15.0) -> None:
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        if _cdp_is_ready(endpoint):
            return
        time.sleep(0.25)
    raise RuntimeError(f"CDP endpoint did not become ready: {endpoint}")


def _cdp_targets(endpoint: str) -> list[dict[str, Any]]:
    url = endpoint.rstrip("/") + "/json/list"
    try:
        with urllib.request.urlopen(url, timeout=2) as response:
            return json.loads(response.read().decode("utf-8"))
    except Exception:
        return []


def _open_devtools_for_target(endpoint: str, *, provider: str) -> None:
    provider_host = "grok.com" if provider == "grok" else "gemini.google.com"
    targets = _cdp_targets(endpoint)
    selected = None
    for target in targets:
        if provider_host in str(target.get("url", "")).lower():
            selected = target
            break
    if selected is None and targets:
        selected = targets[0]
    if selected is None:
        print("[warn] Could not find a CDP target to inspect.")
        return

    frontend_url = str(selected.get("devtoolsFrontendUrl", ""))
    if frontend_url.startswith("/"):
        frontend_url = endpoint.rstrip("/") + frontend_url
    if not frontend_url:
        websocket_url = str(selected.get("webSocketDebuggerUrl", ""))
        if not websocket_url:
            print("[warn] CDP target does not expose devtoolsFrontendUrl or webSocketDebuggerUrl.")
            return
        websocket_param = websocket_url.removeprefix("ws://").removeprefix("wss://")
        frontend_url = f"chrome-devtools://devtools/bundled/inspector.html?ws={websocket_param}"

    print(f"[info] Opening DevTools frontend: {frontend_url}")
    print("[info] Use the DevTools page preview to complete verification/login, then return here and press Enter.")
    _open_browser_url(frontend_url)


def _start_obscura_server(
    *,
    obscura_path: Path,
    port: int,
    stealth: bool,
) -> subprocess.Popen[str]:
    cmd = [str(obscura_path), "serve", "--port", str(port)]
    if stealth:
        cmd.append("--stealth")
    print(f"[info] Starting Obscura: {' '.join(cmd)}")
    return subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )


def _start_chrome_cdp(
    *,
    chrome_path: Path,
    port: int,
    profile_dir: Path,
    url: str,
) -> subprocess.Popen[str]:
    profile_dir.mkdir(parents=True, exist_ok=True)
    profile_dir = profile_dir.resolve()
    cmd = [
        str(chrome_path),
        f"--remote-debugging-port={port}",
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "--new-window",
        url,
    ]
    print(f"[info] Starting Chrome CDP: {' '.join(cmd)}")
    return subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, text=True)


def _start_chrome_manual_login(*, chrome_path: Path, profile_dir: Path, url: str) -> subprocess.Popen[str]:
    profile_dir.mkdir(parents=True, exist_ok=True)
    profile_dir = profile_dir.resolve()
    cmd = [
        str(chrome_path),
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "--new-window",
        url,
    ]
    print(f"[info] Starting Chrome login window: {' '.join(cmd)}")
    return subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, text=True)


def _upload_cookie_file(local_path: Path, target: str) -> None:
    host, remote_path = _split_scp_target(target)
    _run_subprocess(
        ["scp", str(local_path), target],
        fail_message=f"SCP upload failed for target {target}",
    )
    chmod_cmd = f"chmod 600 {shlex.quote(remote_path)}"
    _run_subprocess(
        ["ssh", host, chmod_cmd],
        fail_message=f"Remote chmod failed on {host}:{remote_path}",
    )
    print(f"[ok] Uploaded cookie file to {host}:{remote_path} and applied chmod 600.")


def _is_cloudflare_challenge_only(state: dict[str, Any]) -> bool:
    cookies = state.get("cookies", [])
    origins = state.get("origins", [])
    if not cookies:
        return True

    cookie_names = [str(c.get("name", "")).lower() for c in cookies]
    cloudflare_names = all(name.startswith("__cf") or name.startswith("cf_") for name in cookie_names)
    cloudflare_origins = all(
        "challenges.cloudflare.com" in str(o.get("origin", "")).lower() or not str(o.get("origin", ""))
        for o in origins
    )
    return cloudflare_names and cloudflare_origins


def _provider_host(provider: str) -> str:
    return urlparse(PROVIDER_URLS[provider]).hostname or ""


def _host_matches(host: str, allowed_hosts: tuple[str, ...]) -> bool:
    normalized = host.strip().lower().lstrip(".")
    if not normalized:
        return False
    return any(normalized == allowed or normalized.endswith(f".{allowed}") for allowed in allowed_hosts)


def _cookie_matches_provider(cookie: dict[str, Any], provider: str) -> bool:
    domain = str(cookie.get("domain", "")).strip().lower()
    allowed_domains = PROVIDER_COOKIE_DOMAINS[provider]
    return _host_matches(domain, allowed_domains)


def _origin_matches_provider(origin: dict[str, Any], provider: str) -> bool:
    raw_origin = str(origin.get("origin", "")).strip()
    host = urlparse(raw_origin).hostname or ""
    return _host_matches(host, PROVIDER_ORIGIN_HOSTS[provider])


def _filter_storage_state_for_provider(state: dict[str, Any], provider: str) -> dict[str, Any]:
    cookies = state.get("cookies", [])
    origins = state.get("origins", [])
    filtered_cookies = [
        cookie
        for cookie in cookies
        if isinstance(cookie, dict) and _cookie_matches_provider(cookie, provider)
    ]
    filtered_origins = [
        origin
        for origin in origins
        if isinstance(origin, dict) and _origin_matches_provider(origin, provider)
    ]
    return {
        "cookies": filtered_cookies,
        "origins": filtered_origins,
    }


def _validate_state_or_raise(state: dict[str, Any], provider: str) -> dict[str, Any]:
    filtered = _filter_storage_state_for_provider(state, provider)
    if not filtered["cookies"]:
        raise RuntimeError(
            f"No {provider} cookies found in captured browser state. "
            f"Open {_provider_host(provider)} and complete login before exporting."
        )
    if _is_cloudflare_challenge_only(filtered):
        raise RuntimeError(
            "Detected Cloudflare challenge-only state (no provider session yet). "
            "Please pass verification/login in the browser before exporting cookies."
        )
    return filtered


def _find_provider_page(browser: Any, provider: str) -> Any | None:
    provider_host = "grok.com" if provider == "grok" else "gemini.google.com"
    fallback_page = None
    for context in browser.contexts:
        for page in context.pages:
            if fallback_page is None:
                fallback_page = page
            if provider_host in str(page.url).lower():
                return page
    return fallback_page


def _normalize_cdp_cookie(cookie: dict[str, Any]) -> dict[str, Any]:
    normalized: dict[str, Any] = {
        "name": str(cookie.get("name", "")),
        "value": str(cookie.get("value", "")),
        "domain": str(cookie.get("domain", "")),
        "path": str(cookie.get("path", "/") or "/"),
        "expires": cookie.get("expires", -1),
        "httpOnly": bool(cookie.get("httpOnly", False)),
        "secure": bool(cookie.get("secure", False)),
        "sameSite": str(cookie.get("sameSite", "Lax") or "Lax"),
    }
    if not normalized["sameSite"] or normalized["sameSite"].lower() == "unspecified":
        normalized["sameSite"] = "Lax"
    return normalized


def _capture_page_local_storage(page: Any) -> list[dict[str, str]]:
    try:
        items = page.evaluate(
            """() => {
                const out = [];
                for (let i = 0; i < window.localStorage.length; i += 1) {
                    const name = window.localStorage.key(i);
                    out.push({ name, value: window.localStorage.getItem(name) ?? "" });
                }
                return out;
            }"""
        )
    except Exception as exc:
        print(f"[warn] Failed to capture localStorage: {exc}")
        return []

    normalized: list[dict[str, str]] = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", ""))
        value = item.get("value", "")
        if not name:
            continue
        if not isinstance(value, str):
            value = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        normalized.append({"name": name, "value": value})
    return normalized


def _target_websocket_url(endpoint: str, provider: str) -> str:
    provider_host = "grok.com" if provider == "grok" else "gemini.google.com"
    targets = _cdp_targets(endpoint)
    selected = None
    for target in targets:
        if provider_host in str(target.get("url", "")).lower():
            selected = target
            break
    if selected is None and targets:
        selected = targets[0]
    if selected is None:
        raise RuntimeError("Could not find a CDP page target.")
    websocket_url = str(selected.get("webSocketDebuggerUrl", ""))
    if not websocket_url:
        raise RuntimeError("CDP page target does not expose webSocketDebuggerUrl.")
    return websocket_url


def _send_cdp_command(ws: Any, command_id: int, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {"id": command_id, "method": method}
    if params is not None:
        payload["params"] = params
    ws.send(json.dumps(payload))
    while True:
        message = json.loads(ws.recv())
        if message.get("id") != command_id:
            continue
        if "error" in message:
            error = message["error"]
            raise RuntimeError(f"CDP {method} failed: {error}")
        result = message.get("result", {})
        return result if isinstance(result, dict) else {}


def _cookies_from_document_cookie(document_cookie: str, *, domain: str) -> list[dict[str, Any]]:
    cookies: list[dict[str, Any]] = []
    for part in document_cookie.split(";"):
        if "=" not in part:
            continue
        name, value = part.split("=", maxsplit=1)
        name = name.strip()
        if not name:
            continue
        cookies.append(
            {
                "name": name,
                "value": value.strip(),
                "domain": domain,
                "path": "/",
                "expires": -1,
                "httpOnly": False,
                "secure": True,
                "sameSite": "Lax",
            }
        )
    return cookies


def _capture_cookies_via_raw_cdp(endpoint: str, provider: str, page: Any) -> list[dict[str, Any]]:
    websocket = _import_websocket_client()
    websocket_url = _target_websocket_url(endpoint, provider)
    ws = websocket.create_connection(websocket_url, timeout=10)
    try:
        try:
            cookie_payload = _send_cdp_command(ws, 1, "Network.getAllCookies")
        except RuntimeError as exc:
            print(f"[warn] CDP cookie API unavailable, falling back to document.cookie: {exc}")
            document_cookie = str(page.evaluate("() => document.cookie || ''"))
            domain = str(page.evaluate("() => window.location.hostname"))
            return _cookies_from_document_cookie(document_cookie, domain=domain)
    finally:
        ws.close()
    cookies = [_normalize_cdp_cookie(cookie) for cookie in cookie_payload.get("cookies", [])]
    return cookies


def _capture_storage_state_via_cdp(page: Any, *, endpoint: str, provider: str) -> dict[str, Any]:
    cookies = _capture_cookies_via_raw_cdp(endpoint, provider, page)
    if not cookies:
        print(
            "[warn] No cookies were visible to document.cookie. "
            "If the provider stores auth only in HttpOnly cookies, Obscura v0.1.1 cannot export them via CDP."
        )

    origins: list[dict[str, Any]] = []
    origin = page.evaluate("() => window.location.origin")
    local_storage = _capture_page_local_storage(page)
    if isinstance(origin, str) and origin.startswith("http"):
        origins.append({"origin": origin, "localStorage": local_storage})

    return {"cookies": cookies, "origins": origins}


def _wait_for_login_confirmation() -> None:
    prompt = (
        "Press Enter after login is complete and the app page is fully loaded "
        "(or type 'abort' then Enter to stop): "
    )
    try:
        answer = input(prompt)
    except EOFError:
        raise RuntimeError("Cannot export cookies without explicit operator confirmation on stdin.") from None
    except KeyboardInterrupt as exc:
        raise RuntimeError("Aborted by operator before cookie export.") from exc

    if answer.strip().lower() == "abort":
        raise RuntimeError("Aborted by operator before cookie export.")


def _capture_with_cdp(
    playwright: Any,
    *,
    provider: str,
    url: str,
    cdp_url: str,
    open_devtools: bool,
    full_storage_state: bool,
) -> dict[str, Any]:
    browser = playwright.chromium.connect_over_cdp(cdp_url)
    try:
        page = _find_provider_page(browser, provider)
        if page is None:
            context = browser.contexts[0] if browser.contexts else browser.new_context()
            page = context.new_page()
            page.goto(url, wait_until="domcontentloaded")

        print(f"[info] Attached page: title='{page.title()}' url='{page.url}'")
        if url.split("/")[2] not in str(page.url).lower():
            print(f"[warn] Attached tab is not on {url}. Navigate/login there before pressing Enter.")
        if open_devtools:
            _open_devtools_for_target(cdp_url, provider=provider)
        _wait_for_login_confirmation()
        print(f"[info] Capturing state from: title='{page.title()}' url='{page.url}'")
        if full_storage_state:
            state = page.context.storage_state()
        else:
            state = _capture_storage_state_via_cdp(page, endpoint=cdp_url, provider=provider)
        return _validate_state_or_raise(state, provider)
    finally:
        browser.close()


def _capture_context_storage_with_cdp(playwright: Any, *, cdp_url: str, provider: str) -> dict[str, Any]:
    browser = playwright.chromium.connect_over_cdp(cdp_url)
    try:
        if not browser.contexts:
            raise RuntimeError("Chrome CDP connection has no browser contexts.")
        state = browser.contexts[0].storage_state()
        return _validate_state_or_raise(state, provider)
    finally:
        browser.close()


def _capture_with_playwright_launch(
    playwright: Any,
    *,
    provider: str,
    url: str,
    profile_dir: Path,
    channel: str,
) -> dict[str, Any]:
    profile_dir.mkdir(parents=True, exist_ok=True)
    launch_kwargs: dict[str, Any] = {
        "user_data_dir": str(profile_dir),
        "headless": False,
        "args": ["--disable-blink-features=AutomationControlled"],
    }
    if channel:
        launch_kwargs["channel"] = channel

    context = playwright.chromium.launch_persistent_context(**launch_kwargs)
    try:
        page = context.pages[0] if context.pages else context.new_page()
        page.goto(url, wait_until="domcontentloaded")
        print(f"[info] Current page: title='{page.title()}' url='{page.url}'")
        _wait_for_login_confirmation()
        print(f"[info] Capturing state from: title='{page.title()}' url='{page.url}'")
        state = context.storage_state()
        return _validate_state_or_raise(state, provider)
    finally:
        context.close()


def main() -> int:
    args = _parse_args()
    provider: str = args.provider
    url = PROVIDER_URLS[provider]
    output_path = _resolve_output_path(provider, args.output)
    profile_dir = _resolve_profile_dir(provider, args.profile_dir)
    playwright_profile_dir = _resolve_playwright_profile_dir(provider, args.profile_dir)
    channel = args.channel.strip()
    cdp_url = args.cdp_url.strip()
    engine = args.engine
    sync_playwright = _import_playwright()

    print(f"[info] Provider: {provider}")
    print(f"[info] URL: {url}")
    print(f"[info] Cookie output: {output_path.resolve()}")
    print(f"[info] Engine: {engine}")
    if engine == "playwright-launch":
        print(f"[info] Browser profile: {playwright_profile_dir.resolve()}")
        print(f"[info] Browser channel: {channel or 'bundled chromium'}")
        print("[info] Opening headed Chromium. Please complete login manually in the browser window.")
    elif engine == "chrome-cdp":
        if cdp_url:
            print(f"[info] Chrome CDP URL: {cdp_url}")
            print("[info] Attaching to existing Chrome CDP endpoint.")
        else:
            print(f"[info] Chrome profile: {profile_dir.resolve()}")
            print(f"[info] Chrome port: {args.chrome_port}")
            if args.chrome_login_only:
                print("[info] Opening real Chrome without CDP. Complete verification/login, then press Enter.")
            elif args.chrome_export_only:
                print("[info] Exporting from existing Chrome profile without navigating to provider URL.")
            else:
                print("[info] Opening real Chrome with CDP. Complete verification/login there before exporting.")
    else:
        if cdp_url:
            print(f"[info] Obscura CDP URL: {cdp_url}")
            print("[info] Attaching to existing Obscura CDP endpoint.")
        else:
            print(f"[info] Obscura port: {args.obscura_port}")
            print(f"[info] Obscura stealth: {not args.no_obscura_stealth}")

    managed_process: subprocess.Popen[str] | None = None
    try:
        with sync_playwright() as playwright:
            if engine == "playwright-launch":
                state = _capture_with_playwright_launch(
                    playwright,
                    provider=provider,
                    url=url,
                    profile_dir=playwright_profile_dir,
                    channel=channel,
                )
            else:
                endpoint = cdp_url
                if not endpoint:
                    if engine == "obscura":
                        obscura_path = _ensure_obscura_binary(args.obscura_path, install=args.install_obscura)
                        endpoint = f"http://127.0.0.1:{args.obscura_port}"
                        if _cdp_is_ready(endpoint):
                            print(f"[info] Reusing existing CDP endpoint: {endpoint}")
                        else:
                            managed_process = _start_obscura_server(
                                obscura_path=obscura_path,
                                port=args.obscura_port,
                                stealth=not args.no_obscura_stealth,
                            )
                            _wait_for_cdp(endpoint)
                    else:
                        chrome_path = _find_chrome_binary()
                        if chrome_path is None:
                            raise RuntimeError("Chrome/Edge binary not found. Set CHROME_PATH and retry.")
                        if args.chrome_login_only:
                            managed_process = _start_chrome_manual_login(
                                chrome_path=chrome_path,
                                profile_dir=profile_dir,
                                url=url,
                            )
                            _wait_for_login_confirmation()
                            print("[done] Login-only step completed. Close this Chrome window before export-only step.")
                            return 0
                        endpoint = f"http://127.0.0.1:{args.chrome_port}"
                        if _cdp_is_ready(endpoint):
                            print(f"[info] Reusing existing Chrome CDP endpoint: {endpoint}")
                        else:
                            managed_process = _start_chrome_cdp(
                                chrome_path=chrome_path,
                                port=args.chrome_port,
                                profile_dir=profile_dir,
                                url="about:blank" if args.chrome_export_only else url,
                            )
                            _wait_for_cdp(endpoint, timeout_sec=45.0)
                if engine == "chrome-cdp" and args.chrome_export_only:
                    state = _capture_context_storage_with_cdp(
                        playwright,
                        cdp_url=endpoint,
                        provider=provider,
                    )
                else:
                    state = _capture_with_cdp(
                        playwright,
                        provider=provider,
                        url=url,
                        cdp_url=endpoint,
                        open_devtools=(engine == "obscura" and not args.no_open_devtools),
                        full_storage_state=(engine == "chrome-cdp"),
                    )

            cookies_count, origins_count = _write_storage_state(state=state, output_path=output_path)
            _chmod_owner_only(output_path)
    finally:
        if managed_process is not None:
            managed_process.terminate()
            try:
                managed_process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                managed_process.kill()

    print(
        f"[ok] Cookie file saved: {output_path.resolve()} "
        f"(cookies={cookies_count}, origins={origins_count})"
    )

    if args.scp_target.strip():
        _upload_cookie_file(output_path, args.scp_target.strip())

    print("[done] Cookie refresh completed.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\n[info] Aborted by user.")
        raise SystemExit(130)
    except Exception as exc:  # noqa: BLE001
        print(f"[error] {exc}", file=sys.stderr)
        raise SystemExit(1)
