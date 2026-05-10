from __future__ import annotations

import argparse
import logging
import os
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from botctl import BOT_SERVICES

_LOGGER = logging.getLogger(__name__)
DEFAULT_SUMMARY_INTERVAL_MIN = 15
TELEGRAM_MESSAGE_LIMIT = 3900
_EMPTY_JOURNAL_LINES = {"-- No entries --", "No journal files were found."}
_WARNING_MARKERS = (
    " warning",
    " error",
    " failed",
    " traceback",
    " exception",
    " critical",
)


def fetch_recent_logs(bot_name: str, lines: int = 50) -> str:
    service = BOT_SERVICES.get(bot_name)
    if not service:
        return f"Unknown bot: {bot_name}"
    result = subprocess.run(
        ["journalctl", "-u", service, "-n", str(lines), "--no-pager"],
        capture_output=True,
        text=True,
    )
    return (result.stdout or "")[-3000:] or "(no logs)"


def fetch_error_logs(bot_name: str) -> str:
    service = BOT_SERVICES.get(bot_name)
    if not service:
        return f"Unknown bot: {bot_name}"
    result = subprocess.run(
        ["journalctl", "-u", service, "-p", "warning", "-n", "20", "--no-pager"],
        capture_output=True,
        text=True,
    )
    return result.stdout.strip() or "(no recent warnings)"


def _get_state(service: str) -> str:
    result = subprocess.run(
        ["systemctl", "is-active", service],
        capture_output=True,
        text=True,
    )
    return result.stdout.strip() or "unknown"


def _summary_interval_min() -> int:
    try:
        return max(int(os.getenv("HERMES_SUMMARY_INTERVAL_MIN", str(DEFAULT_SUMMARY_INTERVAL_MIN))), 1)
    except ValueError:
        return DEFAULT_SUMMARY_INTERVAL_MIN


def _summary_detail_lines() -> int:
    try:
        return max(int(os.getenv("HERMES_SUMMARY_DETAIL_LINES", "2")), 0)
    except ValueError:
        return 2


def _warning_lines(service: str, *, minutes: int) -> list[str]:
    result = subprocess.run(
        ["journalctl", "-u", service, "--since", f"-{minutes}min", "--no-pager"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    return [
        line.strip()
        for line in result.stdout.splitlines()
        if _is_warning_line(line)
    ]


def _is_warning_line(line: str) -> bool:
    stripped = line.strip()
    if not stripped or stripped in _EMPTY_JOURNAL_LINES:
        return False
    normalized = f" {stripped.lower()}"
    return any(marker in normalized for marker in _WARNING_MARKERS)


def _truncate_line(line: str, limit: int = 260) -> str:
    if len(line) <= limit:
        return line
    return f"{line[: limit - 3]}..."


def _trim_telegram_message(text: str) -> str:
    if len(text) <= TELEGRAM_MESSAGE_LIMIT:
        return text
    return text[: TELEGRAM_MESSAGE_LIMIT - 40].rstrip() + "\n... truncated for Telegram limit"


def build_summary() -> str:
    now = datetime.now(timezone.utc).strftime("%H:%M UTC")
    interval_min = _summary_interval_min()
    detail_lines = _summary_detail_lines()
    lines = [f"Hermes Bot Summary - {now}", "", "Bot Status:"]
    for bot_name, service in BOT_SERVICES.items():
        state = _get_state(service)
        lines.append(f"  - {bot_name:<18} {state}")

    lines.append("")
    lines.append(f"Last {interval_min} min warnings:")
    for bot_name, service in BOT_SERVICES.items():
        warnings = _warning_lines(service, minutes=interval_min)
        suffix = f"{len(warnings)} warnings" if warnings else "0 warnings"
        lines.append(f"  - {bot_name:<18} {suffix}")
        if warnings and detail_lines > 0:
            for warning in warnings[-detail_lines:]:
                lines.append(f"      - {_truncate_line(warning)}")

    lines.append("")
    lines.append(
        f"Next summary in {interval_min} min. Use /polymarket-bot-manager status for live check."
    )
    return _trim_telegram_message("\n".join(lines))


class ErrorWatcher:
    """Poll journalctl every interval and forward warning/error logs."""

    def __init__(self, notifier_fn, poll_interval_sec: int = 60) -> None:
        self._notify = notifier_fn
        self._poll = poll_interval_sec
        self._seen: set[int] = set()

    def _poll_service(self, bot_name: str, service: str) -> None:
        result = subprocess.run(
            ["journalctl", "-u", service, "--since", f"-{self._poll}s", "--no-pager"],
            capture_output=True,
            text=True,
        )
        lines = "\n".join(line for line in result.stdout.splitlines() if _is_warning_line(line))
        if not lines.strip():
            return
        key = hash(lines)
        if key in self._seen:
            return
        self._seen.add(key)
        self._notify(f"[{bot_name}] warning/error detected:\n```\n{lines[-1500:]}\n```")

    def run(self) -> None:
        while True:
            for bot_name, service in BOT_SERVICES.items():
                try:
                    self._poll_service(bot_name, service)
                except Exception:
                    _LOGGER.exception("hermes_log_monitor.poll_failed service=%s", service)
            time.sleep(self._poll)


def notify_telegram(text: str) -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    users = [u.strip() for u in os.getenv("TELEGRAM_ALLOWED_USERS", "").split(",") if u.strip()]
    if not token or not users:
        return
    data = urllib.parse.urlencode({"text": text}).encode()
    for chat_id in users:
        url = f"https://api.telegram.org/bot{token}/sendMessage?chat_id={chat_id}"
        try:
            urllib.request.urlopen(url, data=data, timeout=10).close()
        except Exception:
            _LOGGER.exception("hermes_log_monitor.telegram_send_failed chat_id=%s", chat_id)


def run_monitor() -> None:
    watcher = ErrorWatcher(notify_telegram)
    threading.Thread(target=watcher.run, daemon=True).start()
    interval = _summary_interval_min() * 60
    while True:
        notify_telegram(build_summary())
        time.sleep(interval)


def main() -> None:
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper())
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", action="store_true")
    args = parser.parse_args()
    if args.run:
        run_monitor()
    else:
        print(build_summary())


if __name__ == "__main__":
    main()
