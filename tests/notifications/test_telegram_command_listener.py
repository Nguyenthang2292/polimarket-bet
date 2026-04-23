from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
import pytest

from src.notifications.telegram_command_listener import TelegramCommandListener


class _StubNotifier:
    def __init__(self) -> None:
        self.messages: list[tuple[str, str]] = []

    def send_async(self, text: str, *, level: str = "info") -> bool:
        self.messages.append((str(text), str(level)))
        return True


class _RichNotifier:
    def __init__(self) -> None:
        self.messages: list[dict[str, object]] = []

    def send_async(
        self,
        text: str,
        *,
        level: str = "info",
        reply_markup: dict | None = None,
        parse_mode: str | None = None,
    ) -> bool:
        self.messages.append(
            {
                "text": str(text),
                "level": str(level),
                "reply_markup": reply_markup,
                "parse_mode": parse_mode,
            }
        )
        return True


def _message_update(*, chat_id: int, text: str, update_id: int = 1) -> dict[str, Any]:
    return {
        "update_id": update_id,
        "message": {
            "chat": {"id": chat_id},
            "text": text,
        },
    }


@pytest.mark.asyncio
async def test_auth_filter_drops_unauthorized_chat() -> None:
    notifier = _StubNotifier()
    called = {"count": 0}

    async def _status(_args: list[str]) -> str:
        called["count"] += 1
        return "ok"

    listener = TelegramCommandListener(
        bot_token="token",
        authorized_chat_id=111,
        notifier=notifier,  # type: ignore[arg-type]
        command_handlers={"status": _status},
    )

    await listener._handle_update(_message_update(chat_id=222, text="/status"))

    assert called["count"] == 0
    assert notifier.messages == []


@pytest.mark.asyncio
async def test_parse_mode_command_routes_arguments() -> None:
    notifier = _StubNotifier()
    captured: dict[str, Any] = {}

    async def _mode(args: list[str]) -> str:
        captured["args"] = list(args)
        return "mode-ok"

    listener = TelegramCommandListener(
        bot_token="token",
        authorized_chat_id=111,
        notifier=notifier,  # type: ignore[arg-type]
        command_handlers={"mode": _mode},
    )

    await listener._handle_update(_message_update(chat_id=111, text="/mode aggressive"))

    assert captured["args"] == ["aggressive"]
    assert notifier.messages[-1][0] == "mode-ok"


@pytest.mark.asyncio
async def test_unknown_command_replies_help_hint() -> None:
    notifier = _StubNotifier()
    listener = TelegramCommandListener(
        bot_token="token",
        authorized_chat_id=111,
        notifier=notifier,  # type: ignore[arg-type]
        command_handlers={},
    )

    await listener._handle_update(_message_update(chat_id=111, text="/doesnotexist"))

    assert any("Unknown command" in text for text, _ in notifier.messages)


@pytest.mark.asyncio
async def test_confirm_flow_for_kill() -> None:
    notifier = _StubNotifier()
    called = {"count": 0}

    async def _kill(_args: list[str]) -> str:
        called["count"] += 1
        return "killed"

    listener = TelegramCommandListener(
        bot_token="token",
        authorized_chat_id=111,
        notifier=notifier,  # type: ignore[arg-type]
        command_handlers={"kill": _kill},
        confirm_window_sec=30,
    )

    await listener._route(command="kill", args=[])
    await listener._route(command="kill", args=["confirm"])

    assert called["count"] == 1
    assert any("confirm" in text.lower() for text, _ in notifier.messages)
    assert any(text == "killed" for text, _ in notifier.messages)


@pytest.mark.asyncio
async def test_confirm_timeout_requires_new_confirmation() -> None:
    notifier = _StubNotifier()
    called = {"count": 0}

    async def _restart(_args: list[str]) -> str:
        called["count"] += 1
        return "restarting"

    listener = TelegramCommandListener(
        bot_token="token",
        authorized_chat_id=111,
        notifier=notifier,  # type: ignore[arg-type]
        command_handlers={"restart": _restart},
        confirm_window_sec=30,
    )

    await listener._route(command="restart", args=[])
    listener._pending_confirms["restart"] = datetime.now(timezone.utc) - timedelta(seconds=1)
    await listener._route(command="restart", args=["confirm"])

    assert called["count"] == 0
    assert sum(1 for text, _ in notifier.messages if "confirm" in text.lower()) >= 2


@pytest.mark.asyncio
async def test_run_retries_after_poll_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    notifier = _StubNotifier()
    listener = TelegramCommandListener(
        bot_token="token",
        authorized_chat_id=111,
        notifier=notifier,  # type: ignore[arg-type]
        command_handlers={},
    )

    stop_event = asyncio.Event()
    calls = {"count": 0}
    sleeps: list[float] = []

    async def _fake_get_updates(*, offset: int) -> list[dict[str, Any]]:
        _ = offset
        calls["count"] += 1
        if calls["count"] == 1:
            raise RuntimeError("network error")
        stop_event.set()
        return []

    async def _fake_sleep(seconds: float) -> None:
        sleeps.append(float(seconds))

    monkeypatch.setattr(listener, "_get_updates", _fake_get_updates)
    monkeypatch.setattr("src.notifications.telegram_command_listener.asyncio.sleep", _fake_sleep)

    await listener.run(stop_event)

    assert calls["count"] >= 2
    assert 5.0 in sleeps


@pytest.mark.asyncio
async def test_run_poll_backoff_grows_after_repeated_failures(monkeypatch: pytest.MonkeyPatch) -> None:
    notifier = _StubNotifier()
    listener = TelegramCommandListener(
        bot_token="token",
        authorized_chat_id=111,
        notifier=notifier,  # type: ignore[arg-type]
        command_handlers={},
    )

    stop_event = asyncio.Event()
    calls = {"count": 0}
    sleeps: list[float] = []

    async def _fake_get_updates(*, offset: int) -> list[dict[str, Any]]:
        _ = offset
        calls["count"] += 1
        if calls["count"] < 3:
            raise RuntimeError("network error")
        stop_event.set()
        return []

    async def _fake_sleep(seconds: float) -> None:
        sleeps.append(float(seconds))

    monkeypatch.setattr(listener, "_get_updates", _fake_get_updates)
    monkeypatch.setattr("src.notifications.telegram_command_listener.asyncio.sleep", _fake_sleep)

    await listener.run(stop_event)

    assert sleeps[:2] == [5.0, 10.0]


@pytest.mark.asyncio
async def test_single_poll_timeout_does_not_notify_telegram(monkeypatch: pytest.MonkeyPatch) -> None:
    notifier = _StubNotifier()
    listener = TelegramCommandListener(
        bot_token="token",
        authorized_chat_id=111,
        notifier=notifier,  # type: ignore[arg-type]
        command_handlers={},
    )

    stop_event = asyncio.Event()
    calls = {"count": 0}

    async def _fake_get_updates(*, offset: int) -> list[dict[str, Any]]:
        _ = offset
        calls["count"] += 1
        if calls["count"] == 1:
            raise httpx.ConnectTimeout("boom")
        stop_event.set()
        return []

    async def _fake_sleep(seconds: float) -> None:
        _ = seconds

    monkeypatch.setattr(listener, "_get_updates", _fake_get_updates)
    monkeypatch.setattr("src.notifications.telegram_command_listener.asyncio.sleep", _fake_sleep)

    await listener.run(stop_event)

    assert notifier.messages == []


@pytest.mark.asyncio
async def test_poll_warning_is_sent_only_after_three_consecutive_failures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    notifier = _StubNotifier()
    listener = TelegramCommandListener(
        bot_token="token",
        authorized_chat_id=111,
        notifier=notifier,  # type: ignore[arg-type]
        command_handlers={},
    )

    stop_event = asyncio.Event()
    calls = {"count": 0}

    async def _fake_get_updates(*, offset: int) -> list[dict[str, Any]]:
        _ = offset
        calls["count"] += 1
        if calls["count"] <= 3:
            raise httpx.ConnectTimeout("boom")
        stop_event.set()
        return []

    async def _fake_sleep(seconds: float) -> None:
        _ = seconds

    monkeypatch.setattr(listener, "_get_updates", _fake_get_updates)
    monkeypatch.setattr("src.notifications.telegram_command_listener.asyncio.sleep", _fake_sleep)

    await listener.run(stop_event)

    assert len(notifier.messages) == 2
    assert "Telegram polling issue" in notifier.messages[0][0]
    assert "x3" in notifier.messages[0][0]
    assert "recovered after 3 failures" in notifier.messages[1][0]


# ---------------------------------------------------------------------------
# Callback query tests
# ---------------------------------------------------------------------------

def _callback_update(*, from_id: int, data: str, callback_id: str = "cid1", update_id: int = 1) -> dict[str, Any]:
    return {
        "update_id": update_id,
        "callback_query": {
            "id": callback_id,
            "from": {"id": from_id},
            "data": data,
        },
    }


@pytest.mark.asyncio
async def test_callback_authorized_user_routed_to_handler() -> None:
    notifier = _StubNotifier()
    captured: dict[str, Any] = {}

    async def _handler(data: str, query: dict) -> str:
        captured["data"] = data
        captured["query"] = query
        return "callback-ok"

    listener = TelegramCommandListener(
        bot_token="token",
        authorized_chat_id=111,
        notifier=notifier,  # type: ignore[arg-type]
        command_handlers={},
        callback_handlers={"ma": _handler},
    )
    async def _noop_answer(cid: str) -> None: ...
    listener._answer_callback = _noop_answer  # type: ignore[method-assign]

    await listener._handle_update(_callback_update(from_id=111, data="ma:help:control"))

    assert captured["data"] == "ma:help:control"
    assert notifier.messages[-1][0] == "callback-ok"


@pytest.mark.asyncio
async def test_callback_unauthorized_user_dropped() -> None:
    notifier = _StubNotifier()
    called = {"count": 0}

    async def _handler(data: str, query: dict) -> str:
        called["count"] += 1
        return "should-not-reach"

    listener = TelegramCommandListener(
        bot_token="token",
        authorized_chat_id=111,
        notifier=notifier,  # type: ignore[arg-type]
        command_handlers={},
        callback_handlers={"ma": _handler},
    )

    await listener._handle_update(_callback_update(from_id=999, data="ma:help"))

    assert called["count"] == 0
    assert notifier.messages == []


@pytest.mark.asyncio
async def test_callback_unknown_prefix_ignored_safely() -> None:
    notifier = _StubNotifier()
    called = {"count": 0}

    async def _handler(data: str, query: dict) -> str:
        called["count"] += 1
        return "reached"

    listener = TelegramCommandListener(
        bot_token="token",
        authorized_chat_id=111,
        notifier=notifier,  # type: ignore[arg-type]
        command_handlers={},
        callback_handlers={"ma": _handler},
    )
    async def _noop_answer(cid: str) -> None: ...
    listener._answer_callback = _noop_answer  # type: ignore[method-assign]

    await listener._handle_update(_callback_update(from_id=111, data="other:action"))

    assert called["count"] == 0
    assert notifier.messages == []


@pytest.mark.asyncio
async def test_callback_crash_does_not_kill_loop() -> None:
    notifier = _StubNotifier()

    async def _crashing(data: str, query: dict) -> str:
        raise RuntimeError("boom in callback")

    listener = TelegramCommandListener(
        bot_token="token",
        authorized_chat_id=111,
        notifier=notifier,  # type: ignore[arg-type]
        command_handlers={},
        callback_handlers={"ma": _crashing},
    )
    async def _noop_answer(cid: str) -> None: ...
    listener._answer_callback = _noop_answer  # type: ignore[method-assign]

    # Must not raise
    await listener._handle_update(_callback_update(from_id=111, data="ma:status"))


@pytest.mark.asyncio
async def test_existing_command_flow_unaffected_by_callback_support() -> None:
    notifier = _StubNotifier()

    async def _status(args: list[str]) -> str:
        return "still-works"

    listener = TelegramCommandListener(
        bot_token="token",
        authorized_chat_id=111,
        notifier=notifier,  # type: ignore[arg-type]
        command_handlers={"status": _status},
        callback_handlers={"ma": lambda d, q: None},
    )

    await listener._handle_update(_message_update(chat_id=111, text="/status"))

    assert notifier.messages[-1][0] == "still-works"


@pytest.mark.asyncio
async def test_callback_can_return_rich_reply_payload() -> None:
    notifier = _RichNotifier()

    async def _handler(data: str, query: dict) -> dict:
        return {
            "text": "menu",
            "reply_markup": {"inline_keyboard": [[{"text": "x", "callback_data": "ma:help:main"}]]},
            "parse_mode": "Markdown",
        }

    listener = TelegramCommandListener(
        bot_token="token",
        authorized_chat_id=111,
        notifier=notifier,  # type: ignore[arg-type]
        command_handlers={},
        callback_handlers={"ma": _handler},
    )

    async def _noop_answer(cid: str) -> None: ...

    listener._answer_callback = _noop_answer  # type: ignore[method-assign]
    await listener._handle_update(_callback_update(from_id=111, data="ma:help:main"))

    assert len(notifier.messages) == 1
    assert notifier.messages[0]["reply_markup"] is not None
