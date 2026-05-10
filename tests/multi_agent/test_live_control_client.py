from __future__ import annotations

import json
import socket

from src.multi_agent.live_control_client import LiveControlClient


class _FakeSocket:
    def __init__(self, *, chunks: list[bytes] | None = None, error: Exception | None = None) -> None:
        self._chunks = list(chunks or [])
        self._error = error
        self.sent: bytes = b""

    def __enter__(self) -> "_FakeSocket":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:  # noqa: ANN001, ANN202
        return None

    def settimeout(self, _timeout: float) -> None:
        return None

    def connect(self, _path: str) -> None:
        if self._error is not None:
            raise self._error

    def sendall(self, payload: bytes) -> None:
        self.sent = payload

    def recv(self, _size: int) -> bytes:
        if self._chunks:
            return self._chunks.pop(0)
        return b""


def test_live_control_client_maps_socket_missing(monkeypatch) -> None:
    monkeypatch.setattr(socket, "AF_UNIX", 1, raising=False)
    fake = _FakeSocket(error=FileNotFoundError("missing"))
    monkeypatch.setattr("socket.socket", lambda *args, **kwargs: fake)

    client = LiveControlClient(socket_path="/tmp/missing.sock", timeout_sec=0.5)
    result = client.call(action="status")

    assert result.ok is False
    assert result.error_code == "socket_missing"


def test_live_control_client_maps_timeout(monkeypatch) -> None:
    monkeypatch.setattr(socket, "AF_UNIX", 1, raising=False)
    fake = _FakeSocket(error=socket.timeout("timeout"))
    monkeypatch.setattr("socket.socket", lambda *args, **kwargs: fake)

    client = LiveControlClient(socket_path="/tmp/timeout.sock", timeout_sec=0.5)
    result = client.call(action="status")

    assert result.ok is False
    assert result.error_code == "timeout"


def test_live_control_client_parses_success_response(monkeypatch) -> None:
    monkeypatch.setattr(socket, "AF_UNIX", 1, raising=False)
    payload = {"ok": True, "message": "ok-live", "data": {"action": "status"}}
    fake = _FakeSocket(chunks=[(json.dumps(payload) + "\n").encode("utf-8")])
    monkeypatch.setattr("socket.socket", lambda *args, **kwargs: fake)

    client = LiveControlClient(socket_path="/tmp/live.sock", timeout_sec=0.5)
    result = client.call(action="status")

    assert result.ok is True
    assert result.message == "ok-live"
    assert result.data == {"action": "status"}
    assert b"\"action\": \"status\"" in fake.sent


def test_live_control_client_maps_unsupported_platform(monkeypatch) -> None:
    monkeypatch.delattr(socket, "AF_UNIX", raising=False)

    client = LiveControlClient(socket_path="/tmp/live.sock", timeout_sec=0.5)
    result = client.call(action="status")

    assert result.ok is False
    assert result.error_code == "unsupported_platform"
