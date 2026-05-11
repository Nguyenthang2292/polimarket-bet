from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from src.live_trading.headless_mod.control import LiveControlRequest, LiveControlServer


class _FakeAsyncServer:
    async def __aenter__(self) -> "_FakeAsyncServer":
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:  # noqa: ANN001, ANN202
        return None

    def close(self) -> None:
        return None

    async def wait_closed(self) -> None:
        return None


def test_live_control_provider_reset_usage_uses_live_namespace() -> None:
    runtime = MagicMock()
    server = LiveControlServer(runtime=runtime, tp_position_service=None)

    with pytest.raises(ValueError) as exc_info:
        server._handlers["provider_reset"](["invalid"])

    assert str(exc_info.value) == "Usage: /live provider_reset [all|grok|gemini]"


@pytest.mark.asyncio
async def test_live_control_rejects_unsupported_protocol_version() -> None:
    server = LiveControlServer(runtime=MagicMock(), tp_position_service=None)

    response = await server._dispatch(
        LiveControlRequest(action="status", version=999, request_id="req-1")
    )

    assert not response.ok
    assert response.request_id == "req-1"
    assert response.error_code == "unsupported_version"


@pytest.mark.asyncio
async def test_live_control_invalid_args_are_structured_errors() -> None:
    server = LiveControlServer(runtime=MagicMock(), tp_position_service=None)

    response = await server._dispatch(
        LiveControlRequest(action="provider_reset", args={"args_list": ["invalid"]}, request_id="req-2")
    )

    assert not response.ok
    assert response.request_id == "req-2"
    assert response.error_code == "invalid_args"
    assert response.message == "Usage: /live provider_reset [all|grok|gemini]"


@pytest.mark.asyncio
async def test_live_control_status_full_returns_structured_data() -> None:
    runtime = MagicMock()
    runtime.is_scan_enabled.return_value = True
    runtime._provider_circuit_snapshot.return_value = {"gemini": {"open": True, "reason": "quota"}}
    runtime.get_account_balance_allowance.return_value = {"account_balance": 12.5}
    runtime._last_open_orders_count = 2
    server = LiveControlServer(runtime=runtime, tp_position_service=None)

    response = await server._dispatch(LiveControlRequest(action="status_full", request_id="req-3"))

    assert response.ok
    assert response.data["scan_enabled"] is True
    assert response.data["open_orders_count"] == 2
    assert response.data["account_balance"] == 12.5
    assert response.data["open_providers"] == ["gemini"]


@pytest.mark.asyncio
async def test_live_control_server_attempts_group_and_permissions(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    runtime = MagicMock()
    socket_path = tmp_path / "live-trading-control.sock"
    stop_event = asyncio.Event()
    stop_event.set()

    chown_calls: list[tuple[str, str | None]] = []
    chmod_calls: list[tuple[str, int]] = []

    def _fake_chown(path: str, user: str | None = None, group: str | None = None) -> None:
        _ = user
        chown_calls.append((path, group))

    def _fake_path_chmod(self: Path, mode: int) -> None:
        chmod_calls.append((str(self), int(mode)))

    async def _fake_start_unix_server(handler, path: str):  # noqa: ANN001, ANN202
        _ = handler
        Path(path).touch()
        return _FakeAsyncServer()

    monkeypatch.setenv("LIVE_CONTROL_SOCKET_GROUP", "hermes-test")
    monkeypatch.setattr("shutil.chown", _fake_chown)
    monkeypatch.setattr("pathlib.Path.chmod", _fake_path_chmod)
    monkeypatch.setattr(asyncio, "start_unix_server", _fake_start_unix_server, raising=False)

    server = LiveControlServer(
        runtime=runtime,
        tp_position_service=None,
        socket_path=socket_path,
    )
    await server.run(stop_event)

    assert (str(socket_path.parent), "hermes-test") in chown_calls
    assert (str(socket_path), "hermes-test") in chown_calls
    assert (str(socket_path.parent), 0o2770) in chmod_calls
    assert (str(socket_path), 0o660) in chmod_calls
