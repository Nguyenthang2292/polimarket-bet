from __future__ import annotations

import argparse
import re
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
_IMMEDIATE_MARKERS = (
    " traceback",
    " exception",
    " critical",
    " service failed",
    " failed with result",
    " module not found",
    " importerror",
    " keyerror",
    " api_key_invalid",
    " auth_failed",
    " order_execution_failed",
)
_COUNT_ONLY_MARKERS = (
    "google_genai.models",
    "afc is enabled",
    "live_signal action=skip",
)
_FIELD_RE = re.compile(r"([a-zA-Z_][a-zA-Z0-9_]*)=([^=]+?)(?=\s+[a-zA-Z_][a-zA-Z0-9_]*=|$)")
_JOURNAL_PREFIX_RE = re.compile(
    r"^[A-Z][a-z]{2}\s+\d+\s+\d\d:\d\d:\d\d\s+\S+\s+\S+(?:\[\d+\])?:\s+"
)
_DIGEST_LOCK = threading.Lock()
_DIGEST_COUNTS: dict[str, int] = {}
_DIGEST_EXAMPLES: dict[str, str] = {}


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


def _is_count_only_line(line: str) -> bool:
    normalized = line.lower()
    return any(marker in normalized for marker in _COUNT_ONLY_MARKERS)


def _is_immediate_line(line: str) -> bool:
    normalized = f" {line.lower()}"
    return any(marker in normalized for marker in _IMMEDIATE_MARKERS)


def _strip_journal_prefix(line: str) -> str:
    return _JOURNAL_PREFIX_RE.sub("", line.strip())


def _extract_fields(line: str) -> dict[str, str]:
    payload = _strip_journal_prefix(line)
    fields: dict[str, str] = {}
    for match in _FIELD_RE.finditer(payload):
        key = match.group(1).strip()
        value = match.group(2).strip().strip(",")
        fields[key] = value
    return fields


def _classify_warning(line: str) -> str:
    normalized = line.lower()
    fields = _extract_fields(line)
    if "stake below minimum tradable size" in normalized:
        return "stake below minimum tradable size"
    if "rate limit" in normalized:
        if "grok" in normalized:
            return "grok rate limit"
        return "provider rate limit"
    if "pytrends" in normalized:
        return "pytrends failed"
    if "provider_circuit.opened_source" in normalized:
        return "provider circuit opened"
    if "auth_failed" in normalized or "api_key_invalid" in normalized:
        return "provider auth/API key failure"
    if fields.get("summary"):
        return fields["summary"][:80]
    if fields.get("error_message"):
        return fields["error_message"][:80]
    stripped = _strip_journal_prefix(line)
    return stripped[:80] or "warning"


def _record_digest(bot_name: str, line: str) -> None:
    if _is_count_only_line(line):
        return
    reason = _classify_warning(line)
    key = f"{bot_name}: {reason}"
    with _DIGEST_LOCK:
        _DIGEST_COUNTS[key] = _DIGEST_COUNTS.get(key, 0) + 1
        _DIGEST_EXAMPLES.setdefault(key, line)


def _consume_digest() -> list[tuple[str, int, str]]:
    with _DIGEST_LOCK:
        items = [
            (key, count, _DIGEST_EXAMPLES.get(key, ""))
            for key, count in _DIGEST_COUNTS.items()
        ]
        _DIGEST_COUNTS.clear()
        _DIGEST_EXAMPLES.clear()
    return sorted(items, key=lambda item: item[1], reverse=True)


def _format_money(value: str | None) -> str:
    if not value:
        return "-"
    try:
        return f"${float(value):.2f}"
    except ValueError:
        return value


def format_immediate_alert(bot_name: str, lines: list[str]) -> str:
    primary = next((line for line in lines if _is_immediate_line(line)), lines[-1] if lines else "")
    fields = _extract_fields(primary)
    reason = _classify_warning(primary)
    service = bot_name.upper()
    now = datetime.now(timezone.utc).strftime("%H:%M:%S UTC")
    market = fields.get("market_name") or fields.get("market_title") or fields.get("market_id") or "-"
    summary = fields.get("summary") or fields.get("error_message") or reason

    card = [
        f"[{service}] ERROR",
        f"Time: {now}",
        f"Event: {fields.get('event') or fields.get('action') or reason}",
        f"Reason: {summary}",
        "",
        f"Market: {market}",
        f"Side: {fields.get('side') or '-'}",
        f"Price: {fields.get('price') or '-'}",
        f"Stake: {_format_money(fields.get('stake') or fields.get('stake_usdc'))}",
        f"Required: {_format_money(fields.get('required_stake'))}",
        "",
        "Action:",
        "- Check /live status",
        f"- Raw logs: /polymarket-bot-manager logs {bot_name} --lines 50",
    ]
    return _trim_telegram_message("\n".join(card))


def _format_digest_lines(max_items: int = 5) -> list[str]:
    items = _consume_digest()
    if not items:
        return ["No warning digest items."]
    lines = ["Top warning issues:"]
    for index, (key, count, _example) in enumerate(items[:max_items], start=1):
        bot_name, reason = key.split(": ", 1)
        lines.append(f"{index}. {bot_name}: {reason} - {count}x")
    return lines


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
    lines = [f"Hermes Bot Summary - {now}", "", "Bot Status:"]
    for bot_name, service in BOT_SERVICES.items():
        state = _get_state(service)
        lines.append(f"  - {bot_name:<18} {state}")

    lines.append("")
    lines.append(f"Warning digest since last summary:")
    lines.extend(_format_digest_lines())

    lines.append("")
    lines.append(f"Journal warning counts in last {interval_min} min:")
    for bot_name, service in BOT_SERVICES.items():
        warnings = _warning_lines(service, minutes=interval_min)
        suffix = f"{len(warnings)} warnings" if warnings else "0 warnings"
        lines.append(f"  - {bot_name:<18} {suffix}")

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
        warning_lines = [line for line in result.stdout.splitlines() if _is_warning_line(line)]
        if not warning_lines:
            return
        for line in warning_lines:
            _record_digest(bot_name, line)

        immediate_lines = [line for line in warning_lines if _is_immediate_line(line)]
        if not immediate_lines:
            return
        key = hash("\n".join(immediate_lines))
        if key in self._seen:
            return
        self._seen.add(key)
        self._notify(format_immediate_alert(bot_name, immediate_lines))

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
