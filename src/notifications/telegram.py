from __future__ import annotations

import logging
import json
import threading
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from queue import Empty, Full, Queue
from typing import Any

import httpx

LOGGER = logging.getLogger(__name__)

_TELEGRAM_MAX_TEXT_LEN = 4096


@dataclass(slots=True)
class _OutboundMessage:
    text: str
    level: str
    reply_markup: dict[str, Any] | None = None
    parse_mode: str | None = None


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _normalize_win_rate_percent(value: float) -> float:
    win = float(value)
    if 0.0 <= win <= 1.0:
        return win * 100.0
    return win


class TelegramNotifier:
    """Best-effort Telegram notifier with queue, retry, and throttle guards."""

    _LEVEL_PREFIX: dict[str, str] = {
        "info": "ℹ️",
        "warning": "⚠️",
        "error": "🚨",
        "signal": "📡",
        "trade": "💰",
    }

    def __init__(
        self,
        bot_token: str,
        chat_id: str,
        *,
        timeout_sec: float = 5.0,
        max_retries: int = 3,
        max_queue_size: int = 200,
        max_messages_per_minute: int = 30,
        drop_oldest_when_full: bool = True,
    ) -> None:
        if not isinstance(bot_token, str):
            raise TypeError("bot_token must be a string")
        if not isinstance(chat_id, str):
            raise TypeError("chat_id must be a string")

        self._bot_token = bot_token.strip()
        self._chat_id = chat_id.strip()
        self._timeout_sec = max(float(timeout_sec), 0.1)
        self._max_retries = max(int(max_retries), 1)
        self._drop_oldest_when_full = bool(drop_oldest_when_full)
        self._max_messages_per_minute = max(int(max_messages_per_minute), 0)

        self._enabled = bool(self._bot_token and self._chat_id)
        self._queue: Queue[_OutboundMessage] = Queue(maxsize=max(int(max_queue_size), 1))
        self._stop_event = threading.Event()
        self._throttle_timestamps: deque[float] = deque()

        self._worker = threading.Thread(target=self._worker_loop, daemon=True, name="telegram-notifier-worker")
        self._worker.start()

        if not self._enabled:
            LOGGER.warning("telegram_notifier_disabled_missing_credentials")

    @property
    def enabled(self) -> bool:
        return self._enabled

    def send(
        self,
        text: str,
        *,
        level: str = "info",
        reply_markup: dict[str, Any] | None = None,
        parse_mode: str | None = None,
    ) -> bool:
        """Send one message synchronously with retries."""
        if not self._enabled:
            return False

        formatted = self._format_level_message(text, level=level)
        chunks = self._split_message_chunks(formatted)
        for idx, chunk in enumerate(chunks):
            chunk_markup = reply_markup if idx == 0 else None
            if not self._send_chunk(
                chunk,
                level=level,
                reply_markup=chunk_markup,
                parse_mode=parse_mode,
            ):
                return False
        return True

    def send_async(
        self,
        text: str,
        *,
        level: str = "info",
        reply_markup: dict[str, Any] | None = None,
        parse_mode: str | None = None,
    ) -> bool:
        """Queue one message without blocking the caller."""
        if not self._enabled:
            return False

        item = _OutboundMessage(
            text=str(text),
            level=str(level or "info"),
            reply_markup=reply_markup,
            parse_mode=parse_mode,
        )
        try:
            self._queue.put_nowait(item)
            return True
        except Full:
            if not self._drop_oldest_when_full:
                LOGGER.warning("telegram_queue_full_drop_newest")
                return False

        try:
            self._queue.get_nowait()
        except Empty:
            return False

        try:
            self._queue.put_nowait(item)
            LOGGER.warning("telegram_queue_full_drop_oldest")
            return True
        except Full:
            LOGGER.warning("telegram_queue_full_drop_newest")
            return False

    def flush(self, *, timeout_sec: float = 5.0) -> None:
        deadline = time.monotonic() + max(float(timeout_sec), 0.0)
        while time.monotonic() < deadline:
            if self._queue.empty():
                return
            time.sleep(0.05)

    def close(self, *, timeout_sec: float = 5.0) -> None:
        if self._stop_event.is_set():
            return
        self._stop_event.set()
        self.flush(timeout_sec=timeout_sec)
        self._worker.join(timeout=max(float(timeout_sec), 0.1))

    def set_my_commands(
        self,
        commands: list[dict[str, str]],
        *,
        scope_chat_id: int | None = None,
    ) -> bool:
        if not self._enabled:
            return False

        normalized_commands: list[dict[str, str]] = []
        for item in commands:
            if not isinstance(item, dict):
                continue
            command = str(item.get("command") or "").strip().lstrip("/")
            description = str(item.get("description") or "").strip()
            if not command or not description:
                continue
            normalized_commands.append({"command": command, "description": description})
        if not normalized_commands:
            return False

        payload: dict[str, Any] = {"commands": json.dumps(normalized_commands)}
        if scope_chat_id is not None:
            payload["scope"] = json.dumps({"type": "chat", "chat_id": int(scope_chat_id)})

        return self._post_api_form("setMyCommands", payload)

    def _worker_loop(self) -> None:
        while True:
            if self._stop_event.is_set() and self._queue.empty():
                break
            try:
                message = self._queue.get(timeout=0.2)
            except Empty:
                continue
            try:
                try:
                    self.send(
                        message.text,
                        level=message.level,
                        reply_markup=message.reply_markup,
                        parse_mode=message.parse_mode,
                    )
                except TypeError:
                    # Backward-compatibility for tests monkeypatching send(text, level=...)
                    self.send(message.text, level=message.level)
            except Exception:
                LOGGER.exception("telegram_async_worker_error")
            finally:
                self._queue.task_done()

    def _enforce_throttle(self) -> None:
        if self._max_messages_per_minute <= 0:
            return
        while True:
            now = time.monotonic()
            while self._throttle_timestamps and (now - self._throttle_timestamps[0]) >= 60.0:
                self._throttle_timestamps.popleft()
            if len(self._throttle_timestamps) < self._max_messages_per_minute:
                self._throttle_timestamps.append(now)
                return
            sleep_for = 60.0 - (now - self._throttle_timestamps[0])
            if sleep_for > 0:
                time.sleep(sleep_for)
            else:
                time.sleep(0.01)

    def _send_chunk(
        self,
        text: str,
        *,
        level: str,
        reply_markup: dict[str, Any] | None,
        parse_mode: str | None,
    ) -> bool:
        payload: dict[str, Any] = {
            "chat_id": self._chat_id,
            "text": str(text),
            "disable_web_page_preview": True,
        }
        if parse_mode:
            payload["parse_mode"] = str(parse_mode)
        if reply_markup:
            payload["reply_markup"] = json.dumps(reply_markup)

        return self._post_api_form(
            "sendMessage",
            payload,
            level=level,
            fallback_without_reply_markup=reply_markup is not None,
        )

    def _post_api_form(
        self,
        method: str,
        payload: dict[str, Any],
        *,
        level: str = "info",
        fallback_without_reply_markup: bool = False,
    ) -> bool:
        url = f"https://api.telegram.org/bot{self._bot_token}/{method}"

        last_error: str | None = None
        for attempt in range(1, self._max_retries + 1):
            try:
                self._enforce_throttle()
                with httpx.Client(timeout=self._timeout_sec) as client:
                    response = client.post(url, data=payload)
                if response.status_code >= 400:
                    if fallback_without_reply_markup and "reply_markup" in payload:
                        fallback_payload = dict(payload)
                        fallback_payload.pop("reply_markup", None)
                        with httpx.Client(timeout=self._timeout_sec) as client:
                            response = client.post(url, data=fallback_payload)
                    if response.status_code >= 400:
                        last_error = f"status={response.status_code} body={response.text[:200]}"
                        raise RuntimeError(last_error)
                body = response.json()
                if not isinstance(body, dict) or not bool(body.get("ok")):
                    last_error = str(body)[:300]
                    raise RuntimeError(f"telegram_api_not_ok: {last_error}")
                return True
            except Exception as exc:
                last_error = str(exc)
                if attempt >= self._max_retries:
                    break
                time.sleep(float(attempt))
        LOGGER.warning("telegram_send_failed", extra={"error": last_error or "unknown", "level": level})
        return False

    @classmethod
    def _emoji_prefix_for(cls, level: str) -> str:
        normalized = str(level or "info").strip().lower()
        return cls._LEVEL_PREFIX.get(normalized, cls._LEVEL_PREFIX["info"])

    @classmethod
    def _normalize_level(cls, level: str) -> str:
        normalized = str(level or "info").strip().lower()
        return normalized if normalized in cls._LEVEL_PREFIX else "info"

    @classmethod
    def _truncate(cls, text: str) -> str:
        raw = str(text)
        if len(raw) <= _TELEGRAM_MAX_TEXT_LEN:
            return raw
        return raw[: _TELEGRAM_MAX_TEXT_LEN - 3] + "..."

    @staticmethod
    def _split_message_chunks(text: str, *, max_len: int = _TELEGRAM_MAX_TEXT_LEN) -> list[str]:
        raw = str(text or "")
        if len(raw) <= max_len:
            return [raw]

        chunks: list[str] = []
        current: list[str] = []
        current_len = 0
        for line in raw.splitlines(keepends=True):
            if len(line) > max_len:
                if current:
                    chunks.append("".join(current).rstrip("\n"))
                    current = []
                    current_len = 0
                start = 0
                while start < len(line):
                    chunks.append(line[start : start + max_len])
                    start += max_len
                continue
            if current_len + len(line) > max_len and current:
                chunks.append("".join(current).rstrip("\n"))
                current = [line]
                current_len = len(line)
            else:
                current.append(line)
                current_len += len(line)
        if current:
            chunks.append("".join(current).rstrip("\n"))
        return [chunk for chunk in chunks if chunk]

    @classmethod
    def _format_level_message(cls, text: str, *, level: str) -> str:
        normalized_level = cls._normalize_level(level)
        prefix = cls._emoji_prefix_for(normalized_level)
        payload = cls._truncate(str(text))
        return f"{prefix} [{normalized_level.upper()}] {payload}"

    @classmethod
    def format_signal_event(
        cls,
        *,
        wallet_address: str,
        market_label: str,
        side: str,
        price: float,
        score: float,
        detected_at: datetime | None = None,
    ) -> str:
        timestamp = (detected_at or _utc_now()).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        wallet_short = str(wallet_address)[:10] + "..."
        return cls._truncate(
            "\n".join(
                [
                    f"[SIGNAL] {timestamp}",
                    f"Wallet: {wallet_short}",
                    f"Market: {market_label}",
                    f"Side: {str(side).upper()} ${float(price):.4f} | Score: {float(score):.1f}",
                ]
            )
        )

    @classmethod
    def format_trade_event(
        cls,
        *,
        market_id: str,
        side: str,
        stake_usdc: float,
        order_id: str,
        status: str,
        pnl_usdc: float | None = None,
    ) -> str:
        lines = [
            f"[TRADE] {status}",
            f"Market: {market_id}",
            f"Side: {str(side).upper()} | Stake: ${float(stake_usdc):.2f}",
            f"Order: {order_id}",
        ]
        if pnl_usdc is not None:
            lines.append(f"PnL: ${float(pnl_usdc):+.2f}")
        return cls._truncate("\n".join(lines))

    @classmethod
    def format_error_event(
        cls,
        *,
        source: str,
        exception_name: str,
        context: str | None = None,
    ) -> str:
        lines = [f"[ERROR] {source}", f"Exception: {exception_name}"]
        if context:
            lines.append(f"Context: {context}")
        return cls._truncate("\n".join(lines))

    @classmethod
    def format_periodic_summary(
        cls,
        *,
        tracked_wallets: int,
        signals_1h: int,
        trades_1h: int,
        pnl_1h: float,
        open_positions: int,
        errors_1h: int,
        uptime: str,
        generated_at: datetime | None = None,
        our_balance_usdc: float | None = None,
        top_wallets: list | None = None,
        multi_agent_lines: list[str] | None = None,
    ) -> str:
        timestamp = (generated_at or _utc_now()).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        balance_str = f"${float(our_balance_usdc):,.2f} USDC" if our_balance_usdc is not None else "N/A"

        lines: list[str] = [
            f"WCOPY Summary - {timestamp}",
            "",
            f"Tracked wallets: {int(tracked_wallets)}",
            f"Signals (1h): {int(signals_1h)}",
            f"Trades (1h): {int(trades_1h)} | PnL: ${float(pnl_1h):+.2f}",
            f"Open positions: {int(open_positions)}",
            f"Errors (1h): {int(errors_1h)}",
            "",
            f"Uptime: {uptime}",
            "",
            f"💰 Balance: {balance_str}",
        ]

        if top_wallets:
            lines.append("")
            lines.append("🏆 Top tracked wallets:")
            for i, w in enumerate(top_wallets, start=1):
                addr = str(w.get("address", ""))
                short = f"{addr[:6]}...{addr[-4:]}" if len(addr) > 10 else addr
                score = float(w.get("score", 0.0))
                win = _normalize_win_rate_percent(float(w.get("win_rate", 0.0)))
                roi = float(w.get("roi_30d", 0.0))
                trades = int(w.get("total_trades", 0))
                last = str(w.get("last_active_str", "unknown"))
                lines.append(f"{i}. {short}  score={score:.1f}  win={win:.0f}%  roi30d={roi:+.1f}%")
                lines.append(f"   Trades: {trades} | Last: {last}")

        if multi_agent_lines:
            lines.append("")
            lines.extend(str(item) for item in multi_agent_lines if str(item).strip())

        return cls._truncate("\n".join(lines))

    def __enter__(self) -> "TelegramNotifier":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()
