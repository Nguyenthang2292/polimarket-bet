from __future__ import annotations

from typing import Any, cast

from src.execution.clob_client import CLOBError
from src.execution.order_heartbeat_service import OrderHeartbeatService


class _StubStopEvent:
    def __init__(self, *, iterations: int) -> None:
        self._iterations = max(int(iterations), 0)
        self._wait_calls = 0
        self._is_set = False

    def clear(self) -> None:
        self._is_set = False
        self._wait_calls = 0

    def is_set(self) -> bool:
        return self._is_set

    def set(self) -> None:
        self._is_set = True

    def wait(self, timeout: float | None = None) -> bool:
        _ = timeout
        self._wait_calls += 1
        if self._wait_calls >= self._iterations:
            self._is_set = True
        return self._is_set


class _StubHeartbeatClient:
    def __init__(self, responses: list[str | Exception | None]) -> None:
        self._responses = list(responses)
        self.calls: list[str] = []

    async def post_heartbeat(self, heartbeat_id: str | None = None) -> str | None:
        self.calls.append("" if heartbeat_id is None else str(heartbeat_id))
        response = self._responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def test_heartbeat_service_bootstraps_with_empty_id_and_rotates_server_ids() -> None:
    client = _StubHeartbeatClient(["hb-1", "hb-2"])
    service = OrderHeartbeatService(clob_client=cast(Any, client), interval_sec=5.0)
    service._stop_event = cast(Any, _StubStopEvent(iterations=2))

    service._loop()

    assert client.calls == ["", "hb-1"]
    assert service._heartbeat_id == "hb-2"


def test_heartbeat_service_resets_session_after_invalid_heartbeat_id() -> None:
    client = _StubHeartbeatClient(
        [
            CLOBError("CLOB heartbeat failed: Invalid Heartbeat ID"),
            "hb-fresh",
        ]
    )
    service = OrderHeartbeatService(clob_client=cast(Any, client), interval_sec=5.0)
    service._heartbeat_id = "stale-id"
    service._stop_event = cast(Any, _StubStopEvent(iterations=2))

    service._loop()

    assert client.calls == ["stale-id", ""]
    assert service._heartbeat_id == "hb-fresh"
