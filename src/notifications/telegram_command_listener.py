from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Awaitable, Callable

import httpx

from .telegram import TelegramNotifier

LOGGER = logging.getLogger(__name__)


CommandHandler = Callable[[list[str]], str | None | Awaitable[str | None]]


class TelegramCommandListener:
    """Long-poll Telegram command listener with single-chat authorization."""

    _CONFIRM_REQUIRED_COMMANDS = {"kill", "restart"}

    def __init__(
        self,
        *,
        bot_token: str,
        authorized_chat_id: int,
        notifier: TelegramNotifier,
        command_handlers: dict[str, CommandHandler],
        long_poll_timeout_sec: int = 30,
        confirm_window_sec: int = 30,
    ) -> None:
        self._bot_token = str(bot_token or "").strip()
        self._authorized_chat_id = int(authorized_chat_id)
        self._notifier = notifier
        self._command_handlers = {
            str(key or "").strip().lower().lstrip("/"): handler
            for key, handler in command_handlers.items()
            if callable(handler)
        }
        self._long_poll_timeout_sec = max(int(long_poll_timeout_sec), 1)
        self._confirm_window_sec = max(int(confirm_window_sec), 1)
        self._pending_confirms: dict[str, datetime] = {}
        self._offset = 0
        self._http_timeout_sec = max(float(self._long_poll_timeout_sec) + 5.0, 10.0)

    async def run(self, stop_event: asyncio.Event) -> None:
        if not self._bot_token:
            LOGGER.error("telegram_command_listener_disabled_missing_bot_token")
            return
        while not stop_event.is_set():
            self._prune_expired_confirms()
            try:
                updates = await self._get_updates(offset=self._offset)
            except _TelegramRateLimit as exc:
                await asyncio.sleep(max(float(exc.retry_after_sec), 1.0))
                continue
            except asyncio.CancelledError:
                raise
            except Exception:
                LOGGER.warning("telegram_command_listener_poll_failed", exc_info=True)
                await asyncio.sleep(5.0)
                continue

            for update in updates:
                if stop_event.is_set():
                    break
                if not isinstance(update, dict):
                    continue
                update_id = int(update.get("update_id") or 0)
                if update_id >= self._offset:
                    self._offset = update_id + 1
                try:
                    await self._handle_update(update)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    LOGGER.warning("telegram_command_listener_handle_update_failed", exc_info=True)

    async def _get_updates(self, *, offset: int) -> list[dict]:
        params: dict[str, object] = {
            "timeout": self._long_poll_timeout_sec,
        }
        if offset > 0:
            params["offset"] = offset
        url = f"https://api.telegram.org/bot{self._bot_token}/getUpdates"
        async with httpx.AsyncClient(timeout=self._http_timeout_sec) as client:
            response = await client.get(url, params=params)

        if response.status_code == 429:
            retry_after = self._extract_retry_after_seconds(response)
            raise _TelegramRateLimit(retry_after_sec=retry_after)
        if response.status_code >= 400:
            raise RuntimeError(f"telegram_get_updates_http_{response.status_code}")

        payload = response.json()
        if not isinstance(payload, dict) or not bool(payload.get("ok")):
            raise RuntimeError("telegram_get_updates_not_ok")
        result = payload.get("result")
        if not isinstance(result, list):
            return []
        return [item for item in result if isinstance(item, dict)]

    async def _handle_update(self, update: dict) -> None:
        message = update.get("message")
        if not isinstance(message, dict):
            message = update.get("edited_message")
            if not isinstance(message, dict):
                return

        text = str(message.get("text") or "").strip()
        if not text.startswith("/"):
            return

        chat_obj = message.get("chat")
        if not isinstance(chat_obj, dict):
            return
        chat_id = int(chat_obj.get("id") or 0)
        if not self._is_authorized(chat_id):
            LOGGER.warning(
                "telegram_command_unauthorized_chat",
                extra={"chat_id": chat_id},
            )
            return

        command, args = self._parse_command(text)
        if not command:
            return
        await self._route(command=command, args=args)

    def _is_authorized(self, chat_id: int) -> bool:
        return int(chat_id) == self._authorized_chat_id

    def _parse_command(self, text: str) -> tuple[str, list[str]]:
        raw_parts = [segment for segment in str(text or "").strip().split() if segment]
        if not raw_parts:
            return "", []
        command = raw_parts[0].lstrip("/")
        if "@" in command:
            command = command.split("@", 1)[0]
        normalized = str(command or "").strip().lower()
        args = [str(part).strip() for part in raw_parts[1:] if str(part).strip()]
        return normalized, args

    async def _route(self, *, command: str, args: list[str]) -> None:
        if command in self._CONFIRM_REQUIRED_COMMANDS:
            if not self._consume_confirm(command=command, args=args):
                self._set_pending_confirm(command)
                await self._reply(
                    f"⚠️ Gửi `/{command} confirm` trong {self._confirm_window_sec}s để xác nhận."
                )
                return

        handler = self._command_handlers.get(command)
        if handler is None:
            await self._reply("❓ Unknown command. Gửi /help.")
            return

        try:
            result = handler(args)
            if asyncio.iscoroutine(result):
                result = await result
        except Exception as exc:
            LOGGER.warning(
                "telegram_command_handler_failed",
                extra={"command": command, "error": str(exc)},
                exc_info=True,
            )
            await self._reply(f"❌ Command failed: {exc}")
            return

        if result is not None and str(result).strip():
            await self._reply(str(result))

    async def _reply(self, text: str) -> None:
        try:
            self._notifier.send_async(str(text), level="info")
        except Exception:
            LOGGER.warning("telegram_command_reply_failed", exc_info=True)

    def _set_pending_confirm(self, command: str) -> None:
        self._pending_confirms[command] = datetime.now(timezone.utc) + timedelta(
            seconds=self._confirm_window_sec
        )

    def _consume_confirm(self, *, command: str, args: list[str]) -> bool:
        if len(args) != 1 or str(args[0]).strip().lower() != "confirm":
            return False
        expiry = self._pending_confirms.get(command)
        if expiry is None:
            return False
        if datetime.now(timezone.utc) > expiry:
            self._pending_confirms.pop(command, None)
            return False
        self._pending_confirms.pop(command, None)
        return True

    def _prune_expired_confirms(self) -> None:
        now = datetime.now(timezone.utc)
        expired = [command for command, expiry in self._pending_confirms.items() if now > expiry]
        for command in expired:
            self._pending_confirms.pop(command, None)

    @staticmethod
    def _extract_retry_after_seconds(response: httpx.Response) -> int:
        try:
            payload = response.json()
        except Exception:
            return 5
        if not isinstance(payload, dict):
            return 5
        params = payload.get("parameters")
        if not isinstance(params, dict):
            return 5
        try:
            return max(int(params.get("retry_after") or 5), 1)
        except (TypeError, ValueError):
            return 5


class _TelegramRateLimit(Exception):
    def __init__(self, *, retry_after_sec: int) -> None:
        super().__init__(f"telegram_rate_limited_retry_after_{retry_after_sec}")
        self.retry_after_sec = int(retry_after_sec)
