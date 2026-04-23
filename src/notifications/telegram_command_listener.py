from __future__ import annotations

import asyncio
import inspect
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, TypedDict

import httpx

from .telegram import TelegramNotifier

LOGGER = logging.getLogger(__name__)


class TelegramReply(TypedDict, total=False):
    text: str
    level: str
    reply_markup: dict[str, Any]
    parse_mode: str


CommandResult = str | TelegramReply | None
CallbackResult = str | TelegramReply | None
CommandHandler = Callable[[list[str]], CommandResult | Awaitable[CommandResult]]
CallbackHandler = Callable[[str, dict], CallbackResult | Awaitable[CallbackResult]]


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
        callback_handlers: dict[str, CallbackHandler] | None = None,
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
        self._callback_handlers: dict[str, CallbackHandler] = {
            str(prefix or "").strip(): handler
            for prefix, handler in (callback_handlers or {}).items()
            if callable(handler)
        }
        self._long_poll_timeout_sec = max(int(long_poll_timeout_sec), 1)
        self._confirm_window_sec = max(int(confirm_window_sec), 1)
        self._pending_confirms: dict[str, datetime] = {}
        self._offset = 0
        self._http_timeout = httpx.Timeout(
            connect=10.0,
            read=max(float(self._long_poll_timeout_sec) + 10.0, 15.0),
            write=10.0,
            pool=5.0,
        )
        self._http_limits = httpx.Limits(
            max_connections=4,
            max_keepalive_connections=2,
            keepalive_expiry=30.0,
        )
        self._client: httpx.AsyncClient | None = None
        self._poll_backoff_base_sec = 5.0
        self._poll_backoff_cap_sec = 30.0
        self._poll_failure_streak = 0
        self._poll_notify_after_failures = 3
        self._poll_notice_cooldown_sec = 300.0
        self._last_poll_notice_at = 0.0

    async def run(self, stop_event: asyncio.Event) -> None:
        if not self._bot_token:
            LOGGER.error("telegram_command_listener_disabled_missing_bot_token")
            return
        async with httpx.AsyncClient(timeout=self._http_timeout, limits=self._http_limits) as client:
            self._client = client
            try:
                while not stop_event.is_set():
                    self._prune_expired_confirms()
                    try:
                        updates = await self._get_updates(offset=self._offset)
                    except _TelegramRateLimit as exc:
                        await self._handle_poll_failure(
                            "rate_limited",
                            detail=str(exc),
                            retry_after_sec=max(float(exc.retry_after_sec), 1.0),
                            notify=True,
                        )
                        continue
                    except _TelegramConflict as exc:
                        await self._handle_poll_failure(
                            "conflict",
                            detail=str(exc),
                            retry_after_sec=max(float(exc.retry_after_sec), 5.0),
                            notify=True,
                        )
                        continue
                    except asyncio.CancelledError:
                        raise
                    except httpx.TimeoutException as exc:
                        await self._handle_poll_failure(
                            "timeout",
                            detail=type(exc).__name__,
                            retry_after_sec=self._next_poll_backoff_sec(),
                            notify=True,
                        )
                        continue
                    except httpx.TransportError as exc:
                        await self._handle_poll_failure(
                            "transport_error",
                            detail=f"{type(exc).__name__}: {exc}",
                            retry_after_sec=self._next_poll_backoff_sec(),
                            notify=True,
                        )
                        continue
                    except Exception as exc:
                        await self._handle_poll_failure(
                            "failed",
                            detail=f"{type(exc).__name__}: {exc}",
                            retry_after_sec=self._next_poll_backoff_sec(),
                            notify=False,
                        )
                        continue

                    await self._handle_poll_recovery()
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
            finally:
                self._client = None

    async def _get_updates(self, *, offset: int) -> list[dict]:
        params: dict[str, object] = {
            "timeout": self._long_poll_timeout_sec,
        }
        if offset > 0:
            params["offset"] = offset
        url = f"https://api.telegram.org/bot{self._bot_token}/getUpdates"
        client = self._client
        if client is None:
            async with httpx.AsyncClient(timeout=self._http_timeout, limits=self._http_limits) as temp_client:
                response = await temp_client.get(url, params=params)
        else:
            response = await client.get(url, params=params)

        if response.status_code == 429:
            retry_after = self._extract_retry_after_seconds(response)
            raise _TelegramRateLimit(retry_after_sec=retry_after)
        if response.status_code == 409:
            raise _TelegramConflict(retry_after_sec=15, detail="telegram_get_updates_http_409")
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
        callback_query = update.get("callback_query")
        if isinstance(callback_query, dict):
            try:
                await self._handle_callback_query(callback_query)
            except asyncio.CancelledError:
                raise
            except Exception:
                LOGGER.warning("telegram_callback_handler_failed", exc_info=True)
            return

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

    async def _handle_callback_query(self, callback_query: dict) -> None:
        callback_id = str(callback_query.get("id") or "")
        from_obj = callback_query.get("from")
        if not isinstance(from_obj, dict):
            return
        from_id = int(from_obj.get("id") or 0)
        if not self._is_authorized(from_id):
            LOGGER.warning("telegram_callback_unauthorized_user", extra={"from_id": from_id})
            return

        await self._answer_callback(callback_id)

        data = str(callback_query.get("data") or "").strip()
        if not data:
            return

        prefix = data.split(":")[0]
        handler = self._callback_handlers.get(prefix)
        if handler is None:
            LOGGER.debug("telegram_callback_unknown_prefix prefix=%s", prefix)
            return

        result = handler(data, callback_query)
        if inspect.isawaitable(result):
            result = await result
        await self._reply_result(result)

    async def _answer_callback(self, callback_id: str) -> None:
        if not callback_id or not self._bot_token:
            return
        url = f"https://api.telegram.org/bot{self._bot_token}/answerCallbackQuery"
        try:
            client = self._client
            if client is None:
                async with httpx.AsyncClient(timeout=self._http_timeout, limits=self._http_limits) as temp_client:
                    await temp_client.post(url, json={"callback_query_id": callback_id})
            else:
                await client.post(url, json={"callback_query_id": callback_id})
        except Exception:
            LOGGER.debug("telegram_answer_callback_failed callback_id=%s", callback_id)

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
            if inspect.isawaitable(result):
                result = await result
        except Exception as exc:
            LOGGER.warning(
                "telegram_command_handler_failed",
                extra={"command": command, "error": str(exc)},
                exc_info=True,
            )
            await self._reply(f"❌ Command failed: {exc}")
            return

        await self._reply_result(result)

    async def _reply_result(self, result: CommandResult | CallbackResult) -> None:
        payload = self._normalize_reply(result)
        if payload is None:
            return
        await self._reply(
            payload["text"],
            level=payload.get("level", "info"),
            reply_markup=payload.get("reply_markup"),
            parse_mode=payload.get("parse_mode"),
        )

    async def _reply(
        self,
        text: str,
        *,
        level: str = "info",
        reply_markup: dict[str, Any] | None = None,
        parse_mode: str | None = "Markdown",
    ) -> None:
        try:
            self._notifier.send_async(
                str(text),
                level=level,
                reply_markup=reply_markup,
                parse_mode=parse_mode,
            )
        except TypeError:
            # Backward-compatibility with simple notifier test doubles.
            self._notifier.send_async(str(text), level=level)
        except Exception:
            LOGGER.warning("telegram_command_reply_failed", exc_info=True)

    @staticmethod
    def _normalize_reply(
        result: CommandResult | CallbackResult,
    ) -> TelegramReply | None:
        if result is None:
            return None
        if isinstance(result, str):
            text = str(result).strip()
            if not text:
                return None
            return {"text": text, "level": "info"}
        if isinstance(result, dict):
            text = str(result.get("text") or "").strip()
            if not text:
                return None
            payload: TelegramReply = {
                "text": text,
                "level": str(result.get("level") or "info"),
            }
            reply_markup = result.get("reply_markup")
            if isinstance(reply_markup, dict):
                payload["reply_markup"] = reply_markup
            parse_mode = result.get("parse_mode")
            if isinstance(parse_mode, str) and parse_mode.strip():
                payload["parse_mode"] = parse_mode.strip()
            return payload
        return {"text": str(result).strip(), "level": "info"}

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

    def _next_poll_backoff_sec(self) -> float:
        exponent = max(self._poll_failure_streak, 0)
        return min(self._poll_backoff_base_sec * (2**exponent), self._poll_backoff_cap_sec)

    async def _handle_poll_failure(
        self,
        error_kind: str,
        *,
        detail: str,
        retry_after_sec: float,
        notify: bool,
    ) -> None:
        self._poll_failure_streak += 1
        wait_for = max(float(retry_after_sec), 1.0)
        LOGGER.warning(
            "telegram_command_listener_poll_%s streak=%s retry_in=%.1fs detail=%s",
            error_kind,
            self._poll_failure_streak,
            wait_for,
            detail,
        )
        if (
            notify
            and self._poll_failure_streak >= self._poll_notify_after_failures
            and self._should_notify_poll_issue()
        ):
            await self._reply(
                f"Telegram polling issue: {error_kind} x{self._poll_failure_streak} ({detail}). retry={wait_for:.0f}s",
                level="warning",
                parse_mode=None,
            )
        await asyncio.sleep(wait_for)

    async def _handle_poll_recovery(self) -> None:
        if self._poll_failure_streak <= 0:
            return
        LOGGER.info(
            "telegram_command_listener_poll_recovered failures=%s",
            self._poll_failure_streak,
        )
        if self._poll_failure_streak >= 3:
            await self._reply(
                f"Telegram polling recovered after {self._poll_failure_streak} failures.",
                level="info",
                parse_mode=None,
            )
        self._poll_failure_streak = 0

    def _should_notify_poll_issue(self) -> bool:
        now = time.monotonic()
        if (now - self._last_poll_notice_at) < self._poll_notice_cooldown_sec:
            return False
        self._last_poll_notice_at = now
        return True


class _TelegramRateLimit(Exception):
    def __init__(self, *, retry_after_sec: int) -> None:
        super().__init__(f"telegram_rate_limited_retry_after_{retry_after_sec}")
        self.retry_after_sec = int(retry_after_sec)


class _TelegramConflict(Exception):
    def __init__(self, *, retry_after_sec: int, detail: str) -> None:
        super().__init__(str(detail))
        self.retry_after_sec = int(retry_after_sec)
