from __future__ import annotations

import threading
import time
from datetime import datetime
from typing import Any, cast

from src.events.schemas import MarketCandidateEvent
from src.config import settings
from src.gui.__main__ import _LiveIngestionScanBackend, _LiveProgramScanController, _PaperProgramScanController
from src.gui.event_bus import AppEventBus


class _DummyScanWorker:
    def __init__(self) -> None:
        self.started = 0
        self._scan_enabled = False

    def start(self) -> None:
        self.started += 1

    def set_scan_enabled(self, enabled: bool) -> None:
        self._scan_enabled = bool(enabled)

    def is_scan_enabled(self) -> bool:
        return self._scan_enabled


class _RecordingEventBus:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, object]]] = []
        self._lock = threading.Lock()

    def publish(self, event_type: str, payload: dict[str, object] | None = None) -> None:
        with self._lock:
            self.events.append((event_type, payload or {}))


class _FakePublisher:
    def __init__(self) -> None:
        self.items: list[object] = []
        self.done = threading.Event()

    def publish(self, event: object) -> None:
        self.items.append(event)
        self.done.set()


class _StubClient:
    async def fetch_sports_markets(self) -> list[MarketCandidateEvent]:
        return [
            MarketCandidateEvent(
                market_id="mkt-001",
                condition_id="cond-001",
                token_yes="yes-001",
                token_no="no-001",
                sport="soccer",
                spread=0.01,
                liquidity=1000.0,
                volume=500.0,
                resolve_time=datetime(2026, 4, 1),
                implied_prob_yes=0.6,
            )
        ]


def test_paper_start_scan_blocked_when_paper_mode_disabled(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", False)
    bus = AppEventBus()
    runtime = _DummyScanWorker()
    resolver = _DummyScanWorker()
    statuses: list[dict[str, object]] = []
    paper_logs: list[dict[str, object]] = []
    paper_statuses: list[dict[str, object]] = []
    bus.subscribe("PAPER_PROGRAM_SCAN_STATUS", lambda payload: statuses.append(payload))
    bus.subscribe("PAPER_LOG_LINE", lambda payload: paper_logs.append(payload))
    bus.subscribe("PAPER_STATUS", lambda payload: paper_statuses.append(payload))

    controller = _PaperProgramScanController(bus=bus, runtime=runtime, resolver=resolver)
    controller.start_scan()
    bus.drain()

    assert runtime.is_scan_enabled() is False
    assert resolver.is_scan_enabled() is False
    assert statuses[-1]["state"] == "STOPPED"
    assert statuses[-1]["reason"] == "program scan blocked: paper mode disabled"
    assert any("Paper Mode is OFF" in str(item.get("message")) for item in paper_logs)
    assert any(item.get("reason") == "program scan blocked: paper mode disabled" for item in paper_statuses)


def test_paper_start_scan_runs_when_paper_mode_enabled(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", True)
    bus = AppEventBus()
    runtime = _DummyScanWorker()
    resolver = _DummyScanWorker()
    statuses: list[dict[str, object]] = []
    bus.subscribe("PAPER_PROGRAM_SCAN_STATUS", lambda payload: statuses.append(payload))

    controller = _PaperProgramScanController(bus=bus, runtime=runtime, resolver=resolver)
    controller.start_scan()
    bus.drain()

    assert runtime.is_scan_enabled() is True
    assert resolver.is_scan_enabled() is True
    assert statuses[-1]["state"] == "RUNNING"
    assert statuses[-1]["reason"] == "program scan started from control panel"


def test_live_scan_blocked_when_paper_mode_enabled(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", True)
    bus = AppEventBus()
    backend = _DummyScanWorker()
    statuses: list[dict[str, object]] = []
    bus.subscribe("LIVE_PROGRAM_SCAN_STATUS", lambda payload: statuses.append(payload))

    controller = _LiveProgramScanController(bus=bus, backend=backend)
    controller.start_scan()
    bus.drain()

    assert backend.is_scan_enabled() is False
    assert statuses[-1]["state"] == "STOPPED"
    assert statuses[-1]["available"] is False
    assert statuses[-1]["reason"] == "live program scan blocked: paper mode enabled"


def test_live_scan_unavailable_without_backend(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", False)
    bus = AppEventBus()
    statuses: list[dict[str, object]] = []
    bus.subscribe("LIVE_PROGRAM_SCAN_STATUS", lambda payload: statuses.append(payload))

    controller = _LiveProgramScanController(bus=bus, backend=None)
    controller.start_scan()
    bus.drain()

    assert statuses[-1]["state"] == "UNAVAILABLE"
    assert statuses[-1]["available"] is False
    assert statuses[-1]["reason"] == "live program scan unavailable: no live worker backend"


def test_live_scan_runs_with_backend(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", False)
    bus = AppEventBus()
    backend = _DummyScanWorker()
    statuses: list[dict[str, object]] = []
    bus.subscribe("LIVE_PROGRAM_SCAN_STATUS", lambda payload: statuses.append(payload))

    controller = _LiveProgramScanController(bus=bus, backend=backend)
    controller.start_scan()
    bus.drain()

    assert backend.started >= 1
    assert backend.is_scan_enabled() is True
    assert statuses[-1]["state"] == "RUNNING"
    assert statuses[-1]["available"] is True
    assert statuses[-1]["reason"] == "live program scan started from control panel"


def test_live_ingestion_backend_runs_real_cycle(monkeypatch) -> None:
    monkeypatch.setattr(settings, "paper_mode", False)
    bus = _RecordingEventBus()
    publisher = _FakePublisher()
    backend = _LiveIngestionScanBackend(
        bus=cast(Any, bus),
        publisher=cast(Any, publisher),
        client=cast(Any, _StubClient()),
        cycle_seconds=0.1,
    )

    try:
        backend.start()
        backend.set_scan_enabled(True)

        deadline = time.time() + 1.0
        while time.time() < deadline and not publisher.done.is_set():
            time.sleep(0.02)

        assert publisher.done.is_set()
        assert backend.is_scan_enabled() is True
        live_statuses = [payload for event_type, payload in bus.events if event_type == "LIVE_STATUS"]
        assert any(payload.get("source") == "ingestion.worker" for payload in live_statuses)
        assert any(payload.get("scan_state") == "SCANNING" for payload in live_statuses)
        assert any(payload.get("scan_state") == "IDLE" for payload in live_statuses)
    finally:
        backend.stop()


def test_live_ingestion_backend_stop_disables_engine_state() -> None:
    bus = _RecordingEventBus()
    backend = _LiveIngestionScanBackend(
        bus=cast(Any, bus),
        publisher=cast(Any, _FakePublisher()),
        client=cast(Any, _StubClient()),
        cycle_seconds=0.1,
    )

    backend.start()
    backend.stop()

    live_statuses = [payload for event_type, payload in bus.events if event_type == "LIVE_STATUS"]
    assert live_statuses
    assert live_statuses[-1]["engine_state"] == "STOPPED"
    assert live_statuses[-1]["scan_state"] == "STOPPED"
