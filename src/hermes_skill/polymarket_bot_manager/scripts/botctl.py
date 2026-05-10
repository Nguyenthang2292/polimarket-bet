from __future__ import annotations

import argparse
import json
import secrets
import subprocess
import time
from pathlib import Path
from typing import Literal

BOT_SERVICES: dict[str, str] = {
    "btc_auto": "btc-auto.service",
    "live_trading": "live-trading.service",
    "multi_agents": "polimarket-agent.service",
    "hermes": "hermes.service",
    "hermes_orchestrator": "hermes-orchestrator.service",
}

Action = Literal["start", "stop", "restart"]
CONFIRM_PATH = Path("/run/hermes-botctl/confirm_stop_hermes.json")
HERMES_STOP_HELPER = "/usr/local/sbin/hermes-confirm-stop"
CONFIRM_TTL_SEC = 120


def control_bot(bot_name: str, action: Action) -> str:
    service = BOT_SERVICES.get(bot_name)
    if not service:
        known = ", ".join(sorted(BOT_SERVICES))
        return f"Unknown bot '{bot_name}'. Known: {known}"
    if bot_name == "hermes" and action in {"start", "stop", "restart"}:
        return (
            "Direct start/stop/restart of hermes is blocked. "
            "Use `python scripts/botctl.py stop hermes` for confirmed stop; "
            "start/restart requires SSH/root."
        )

    try:
        result = subprocess.run(
            ["sudo", "/bin/systemctl", action, service],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except subprocess.TimeoutExpired:
        return f"[TIMEOUT] systemctl {action} {service}"

    if result.returncode == 0:
        return f"[OK] {action} {bot_name}"
    output = (result.stderr or result.stdout or "").strip()
    return f"[ERROR] {output or 'systemctl failed'}"


def get_all_status() -> str:
    lines: list[str] = []
    for bot_name, service in BOT_SERVICES.items():
        result = subprocess.run(
            ["/bin/systemctl", "is-active", service],
            capture_output=True,
            text=True,
        )
        state = result.stdout.strip() or "unknown"
        lines.append(f"{bot_name}: {state}")
    return "\n".join(lines)


def request_stop_hermes_confirmation() -> str:
    token = secrets.token_urlsafe(12)
    CONFIRM_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIRM_PATH.write_text(
        json.dumps({"token": token, "expires_at": time.time() + CONFIRM_TTL_SEC}),
        encoding="utf-8",
    )
    CONFIRM_PATH.chmod(0o660)
    return (
        "Stopping hermes will kill the Telegram control surface. "
        f"To confirm within {CONFIRM_TTL_SEC}s, run: "
        f"python scripts/botctl.py confirm-stop-hermes --token {token}"
    )


def confirm_stop_hermes(token: str) -> str:
    result = subprocess.run(
        ["sudo", HERMES_STOP_HELPER, token],
        capture_output=True,
        text=True,
        timeout=10,
    )
    output = (result.stdout or result.stderr or "").strip()
    if result.returncode == 0:
        return output or "[OK] hermes stop requested"
    return f"[ERROR] {output or 'hermes stop helper failed'}"


def fetch_logs(bot_name: str, *, lines: int = 50, priority: str | None = None) -> str:
    service = BOT_SERVICES.get(bot_name)
    if not service:
        return f"Unknown bot: {bot_name}"

    cmd = [
        "/bin/journalctl",
        "-u",
        service,
        "-n",
        str(max(1, min(lines, 200))),
        "--no-pager",
    ]
    if priority:
        cmd.extend(["-p", priority])
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
    output = (result.stdout or result.stderr or "").strip()
    return output[-3500:] if output else "(no logs)"


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")

    for name in ("start", "stop", "restart"):
        p = sub.add_parser(name)
        p.add_argument("bot_name", choices=sorted(BOT_SERVICES))

    p = sub.add_parser("logs")
    p.add_argument("bot_name", choices=sorted(BOT_SERVICES))
    p.add_argument("--lines", type=int, default=50)

    p = sub.add_parser("errors")
    p.add_argument("bot_name", choices=sorted(BOT_SERVICES))

    p = sub.add_parser("confirm-stop-hermes")
    p.add_argument("--token", required=True)

    args = parser.parse_args()
    if args.cmd == "status":
        print(get_all_status())
    elif args.cmd == "stop" and args.bot_name == "hermes":
        print(request_stop_hermes_confirmation())
    elif args.cmd in {"start", "stop", "restart"}:
        print(control_bot(args.bot_name, args.cmd))
    elif args.cmd == "logs":
        print(fetch_logs(args.bot_name, lines=args.lines))
    elif args.cmd == "errors":
        print(fetch_logs(args.bot_name, lines=50, priority="warning"))
    elif args.cmd == "confirm-stop-hermes":
        print(confirm_stop_hermes(args.token))


if __name__ == "__main__":
    main()
