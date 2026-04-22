from __future__ import annotations

import asyncio
import logging

from .telegram import TelegramNotifier
from .telegram_command_listener import CallbackHandler, CommandHandler, TelegramCommandListener

LOGGER = logging.getLogger(__name__)


class TelegramCommandRouter:
    """Single long-poll router that aggregates handlers from multiple runtimes.

    Prevents the race condition that arises when RUN_MODE=all would otherwise
    start two simultaneous getUpdates long-poll loops (one per runtime).
    """

    def __init__(
        self,
        *,
        bot_token: str,
        authorized_chat_id: int,
        notifier: TelegramNotifier,
        long_poll_timeout_sec: int = 30,
        confirm_window_sec: int = 30,
    ) -> None:
        self._bot_token = str(bot_token or "").strip()
        self._authorized_chat_id = int(authorized_chat_id)
        self._notifier = notifier
        self._long_poll_timeout_sec = max(int(long_poll_timeout_sec), 1)
        self._confirm_window_sec = max(int(confirm_window_sec), 1)
        self._command_handlers: dict[str, CommandHandler] = {}
        self._callback_handlers: dict[str, CallbackHandler] = {}

    def register_commands(self, handlers: dict[str, CommandHandler]) -> None:
        """Register command handlers; raises ValueError on collision."""
        collisions = set(handlers) & set(self._command_handlers)
        if collisions:
            raise ValueError(f"Command handler collision: {sorted(collisions)}")
        self._command_handlers.update(handlers)

    def register_callbacks(self, handlers: dict[str, CallbackHandler]) -> None:
        """Register callback prefix handlers; raises ValueError on collision."""
        collisions = set(handlers) & set(self._callback_handlers)
        if collisions:
            raise ValueError(f"Callback handler collision: {sorted(collisions)}")
        self._callback_handlers.update(handlers)

    async def run(self, stop_event: asyncio.Event) -> None:
        """Start the single long-poll listener and run until stop_event is set."""
        listener = TelegramCommandListener(
            bot_token=self._bot_token,
            authorized_chat_id=self._authorized_chat_id,
            notifier=self._notifier,
            command_handlers=self._command_handlers,
            callback_handlers=self._callback_handlers,
            long_poll_timeout_sec=self._long_poll_timeout_sec,
            confirm_window_sec=self._confirm_window_sec,
        )
        LOGGER.info(
            "telegram_router_starting commands=%s callback_prefixes=%s",
            sorted(self._command_handlers),
            sorted(self._callback_handlers),
        )
        await listener.run(stop_event)
