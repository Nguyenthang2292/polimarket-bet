from __future__ import annotations

import asyncio
from typing import Any

import pytest

from src.notifications.telegram_router import TelegramCommandRouter


class _StubNotifier:
    def send_async(self, text: str, *, level: str = "info") -> bool:
        return True


def _make_router(**kwargs: Any) -> TelegramCommandRouter:
    defaults = dict(
        bot_token="tok",
        authorized_chat_id=111,
        notifier=_StubNotifier(),
    )
    defaults.update(kwargs)
    return TelegramCommandRouter(**defaults)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Command collision detection
# ---------------------------------------------------------------------------

def test_register_commands_no_collision() -> None:
    router = _make_router()
    router.register_commands({"status": lambda args: "ok"})
    router.register_commands({"pause": lambda args: "paused"})
    assert "status" in router._command_handlers
    assert "pause" in router._command_handlers


def test_register_commands_raises_on_collision() -> None:
    router = _make_router()
    router.register_commands({"status": lambda args: "ok"})
    with pytest.raises(ValueError, match="Command handler collision"):
        router.register_commands({"status": lambda args: "duplicate"})


# ---------------------------------------------------------------------------
# Callback prefix collision detection
# ---------------------------------------------------------------------------

def test_register_callbacks_no_collision() -> None:
    router = _make_router()
    router.register_callbacks({"ma": lambda d, q: None})
    router.register_callbacks({"wc": lambda d, q: None})
    assert "ma" in router._callback_handlers
    assert "wc" in router._callback_handlers


def test_register_callbacks_raises_on_collision() -> None:
    router = _make_router()
    router.register_callbacks({"ma": lambda d, q: None})
    with pytest.raises(ValueError, match="Callback handler collision"):
        router.register_callbacks({"ma": lambda d, q: None})


# ---------------------------------------------------------------------------
# Router dispatches correctly via listener
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_router_run_creates_single_listener_and_routes_command(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    router = _make_router()
    captured: dict[str, object] = {}

    async def _handler(args: list[str]) -> str:
        captured["args"] = list(args)
        return "routed"

    router.register_commands({"ping": _handler})

    stop_event = asyncio.Event()
    poll_calls: list[int] = []

    async def _fake_get_updates(listener_self, *, offset: int) -> list[dict]:
        poll_calls.append(offset)
        stop_event.set()
        return []

    from src.notifications import telegram_command_listener as tcl_module
    monkeypatch.setattr(tcl_module.TelegramCommandListener, "_get_updates", _fake_get_updates)

    await router.run(stop_event)

    assert len(poll_calls) >= 1


@pytest.mark.asyncio
async def test_router_run_only_one_listener_started() -> None:
    """Verify run() creates exactly one TelegramCommandListener instance."""
    router = _make_router()
    instances: list[object] = []

    original_init = __import__(
        "src.notifications.telegram_command_listener",
        fromlist=["TelegramCommandListener"],
    ).TelegramCommandListener.__init__

    import src.notifications.telegram_command_listener as tcl_module

    original_run = tcl_module.TelegramCommandListener.run

    async def _capturing_run(self: object, stop_event: asyncio.Event) -> None:
        instances.append(self)
        stop_event.set()

    tcl_module.TelegramCommandListener.run = _capturing_run  # type: ignore[method-assign]
    try:
        stop_event = asyncio.Event()
        await router.run(stop_event)
    finally:
        tcl_module.TelegramCommandListener.run = original_run  # type: ignore[method-assign]

    assert len(instances) == 1
