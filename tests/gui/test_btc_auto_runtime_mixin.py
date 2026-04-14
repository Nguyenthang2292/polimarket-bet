from __future__ import annotations

from types import SimpleNamespace
from typing import Any, cast

from src.gui.panels.btc_auto_parts.btc_auto_runtime_mixin import BTCAutoRuntimeMixin


def test_bounded_backoff_is_clamped() -> None:
    assert BTCAutoRuntimeMixin._bounded_backoff_seconds(1, 1.0) == 1.0
    assert BTCAutoRuntimeMixin._bounded_backoff_seconds(2, 1.0) == 2.0
    assert BTCAutoRuntimeMixin._bounded_backoff_seconds(3, 1.0) == 4.0
    assert BTCAutoRuntimeMixin._bounded_backoff_seconds(4, 1.0) == 8.0
    assert BTCAutoRuntimeMixin._bounded_backoff_seconds(5, 1.0) == 8.0
    assert BTCAutoRuntimeMixin._bounded_backoff_seconds(99, 1.0) == 8.0


def test_run_loop_error_burst_backoff_and_no_spawn_leak() -> None:
    class _StopEvent:
        def __init__(self) -> None:
            self.wait_calls = 0
            self.timeouts: list[float] = []

        def is_set(self) -> bool:
            return False

        def wait(self, timeout: float) -> bool:
            self.wait_calls += 1
            self.timeouts.append(float(timeout))
            return self.wait_calls >= 3

    class _Harness:
        def __init__(self) -> None:
            self._config = SimpleNamespace(signal=SimpleNamespace(poll_interval_sec=1.0))
            self._stop_event = _StopEvent()
            self._worker_thread = None
            self.errors: list[dict[str, Any]] = []

        @staticmethod
        def _bounded_backoff_seconds(error_streak: int, poll_interval_sec: float) -> float:
            return BTCAutoRuntimeMixin._bounded_backoff_seconds(error_streak, poll_interval_sec)

        async def _tick(self) -> None:
            raise RuntimeError("boom")

        def _emit_runtime(self, payload: dict[str, Any]) -> None:
            self.errors.append(dict(payload))

    harness = _Harness()
    BTCAutoRuntimeMixin._run_loop(cast(Any, harness))

    assert harness._worker_thread is None
    assert [int(item["error_streak"]) for item in harness.errors] == [1, 2, 3]
    assert [float(item["backoff_sec"]) for item in harness.errors] == [1.0, 2.0, 4.0]
    assert harness._stop_event.timeouts == [1.0, 2.0, 4.0]


def test_runtime_event_branch_error_is_isolated_with_diagnostic_log() -> None:
    class _Harness:
        def __init__(self) -> None:
            self.logs: list[str] = []
            self.sync_calls = 0
            self.refresh_calls = 0
            self._latest_signal: dict[str, Any] = {}
            self._selected_symbol = ""
            self._candidate_count = 0
            self._bus = SimpleNamespace(publish=lambda *_args, **_kwargs: None)

        @staticmethod
        def _payload_dict(payload: Any) -> dict[str, Any]:
            return dict(payload) if isinstance(payload, dict) else {}

        def _append_log(self, message: str, *, level: str | None = None) -> None:
            _ = level
            self.logs.append(str(message))

        def _handle_skip_runtime_event(self, _data: dict[str, Any]) -> None:
            raise ValueError("skip branch failed")

        def _sync_ui_from_state(self) -> None:
            self.sync_calls += 1

        def _refresh_start_stop_buttons(self) -> None:
            self.refresh_calls += 1

        def _stop_worker(self) -> None:
            return None

    harness = _Harness()
    BTCAutoRuntimeMixin._on_runtime_event(cast(Any, harness), {"type": "SKIP", "message": "x"})

    assert any("runtime handler error[SKIP]: skip branch failed" in msg for msg in harness.logs)
    assert harness.sync_calls == 1
    assert harness.refresh_calls == 1
