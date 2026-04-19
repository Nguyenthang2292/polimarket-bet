from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from src.gui import __main__ as gui_main


class _FakeBus:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []
        self.subscriptions: dict[str, Any] = {}

    def publish(self, event_type: str, payload: Any = None) -> None:
        data = payload if isinstance(payload, dict) else {}
        self.events.append((event_type, data))

    def subscribe(self, event_type: str, callback: Any) -> None:
        self.subscriptions[event_type] = callback


class _FakeRuntime:
    def __init__(self, *, config: Any, event_publisher: Any = None, event_bus: Any = None) -> None:
        self.config = config
        self.event_publisher = event_publisher or getattr(event_bus, "publish", None)

    async def run(self) -> None:
        return None

    async def stop(self) -> None:
        return None

    def enqueue_tp_close_result(self, _payload: dict[str, Any]) -> None:
        return None

    def query_wallets_page(self, query_payload: dict[str, Any]) -> dict[str, Any]:
        return {
            "items": [{"address": "0x1"}],
            "wallets": [{"address": "0x1"}],
            "total": 1,
            "page": int(query_payload.get("page") or 1),
            "page_size": int(query_payload.get("page_size") or 50),
            "has_more": False,
            "sort": list(query_payload.get("sort") or []),
            "filter": dict(query_payload.get("filter") or {}),
        }

    def query_positions_page(self, query_payload: dict[str, Any]) -> dict[str, Any]:
        return {
            "items": [{"market_id": "m1"}],
            "positions": [{"market_id": "m1"}],
            "total": 1,
            "page": int(query_payload.get("page") or 1),
            "page_size": int(query_payload.get("page_size") or 50),
            "has_more": False,
            "sort": list(query_payload.get("sort") or []),
            "filter": dict(query_payload.get("filter") or {}),
        }


class _FakeRuntimeCrash(_FakeRuntime):
    async def run(self) -> None:
        raise RuntimeError("boom")


class _FakeRuntimeDuneTimeout(_FakeRuntime):
    async def run(self) -> None:
        raise RuntimeError("Dune query 7314424 failed after 3 attempts")


def _read_yaml(path: Path) -> dict[str, Any]:
    loaded = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if isinstance(loaded, dict):
        return loaded
    return {}


def test_toggle_enabled_true_persists_yaml_and_starts_runtime(monkeypatch, tmp_path: Path) -> None:
    config_path = tmp_path / "control_config.yaml"
    config_path.write_text(
        yaml.safe_dump({"wallet_copy": {"enabled": False, "scanner": {"track_top_n": 12}}}),
        encoding="utf-8",
    )

    monkeypatch.setattr(gui_main, "WalletCopyRuntime", _FakeRuntime)
    bus = _FakeBus()
    controller = gui_main._WalletCopyRuntimeController(bus=bus, wallet_copy_payload={"enabled": False})

    started = {"count": 0}
    monkeypatch.setattr(controller, "start", lambda: started.__setitem__("count", started["count"] + 1))

    controller.toggle_enabled(True, config_path)

    raw = _read_yaml(config_path)
    assert raw["wallet_copy"]["enabled"] is True
    assert started["count"] == 1
    assert isinstance(controller._runtime, _FakeRuntime)
    assert controller._config.enabled is True


def test_toggle_enabled_false_persists_yaml_and_stops_runtime(monkeypatch, tmp_path: Path) -> None:
    config_path = tmp_path / "control_config.yaml"
    config_path.write_text(yaml.safe_dump({"wallet_copy": {"enabled": True}}), encoding="utf-8")

    monkeypatch.setattr(gui_main, "WalletCopyRuntime", _FakeRuntime)
    bus = _FakeBus()
    controller = gui_main._WalletCopyRuntimeController(bus=bus, wallet_copy_payload={"enabled": True})

    stopped = {"count": 0}
    monkeypatch.setattr(controller, "stop", lambda: stopped.__setitem__("count", stopped["count"] + 1))

    controller.toggle_enabled(False, config_path)

    raw = _read_yaml(config_path)
    assert raw["wallet_copy"]["enabled"] is False
    assert stopped["count"] == 1
    assert controller._runtime is None
    assert controller._config.enabled is False
    assert bus.events[-1][0] == "WALLET_COPY_RUNTIME_STATUS"
    assert bus.events[-1][1]["state"] == "DISABLED"


def test_toggle_enabled_creates_runtime_when_missing(monkeypatch, tmp_path: Path) -> None:
    config_path = tmp_path / "control_config.yaml"
    config_path.write_text(yaml.safe_dump({"wallet_copy": {"enabled": False}}), encoding="utf-8")

    monkeypatch.setattr(gui_main, "WalletCopyRuntime", _FakeRuntime)
    bus = _FakeBus()
    controller = gui_main._WalletCopyRuntimeController(bus=bus, wallet_copy_payload={"enabled": False})

    started = {"count": 0}
    monkeypatch.setattr(controller, "start", lambda: started.__setitem__("count", started["count"] + 1))

    assert controller._runtime is None
    controller.toggle_enabled(True, config_path)

    assert isinstance(controller._runtime, _FakeRuntime)
    assert started["count"] == 1


def test_toggle_enabled_handles_yaml_missing_wallet_copy_block(monkeypatch, tmp_path: Path) -> None:
    config_path = tmp_path / "control_config.yaml"
    config_path.write_text(yaml.safe_dump({"paper": {"enabled": True}}), encoding="utf-8")

    monkeypatch.setattr(gui_main, "WalletCopyRuntime", _FakeRuntime)
    bus = _FakeBus()
    controller = gui_main._WalletCopyRuntimeController(bus=bus, wallet_copy_payload=None)

    started = {"count": 0}
    monkeypatch.setattr(controller, "start", lambda: started.__setitem__("count", started["count"] + 1))

    controller.toggle_enabled(True, config_path)

    raw = _read_yaml(config_path)
    assert "wallet_copy" in raw
    assert raw["wallet_copy"]["enabled"] is True
    assert started["count"] == 1


def test_query_wallets_page_returns_empty_shape_when_runtime_missing(monkeypatch) -> None:
    monkeypatch.setattr(gui_main, "WalletCopyRuntime", _FakeRuntime)
    bus = _FakeBus()
    controller = gui_main._WalletCopyRuntimeController(bus=bus, wallet_copy_payload={"enabled": False})

    payload = controller.query_wallets_page(
        {"page": 3, "page_size": 25, "sort": [{"column": "score", "direction": "desc"}], "filter": {"search": "0x", "preset": "tracked"}}
    )

    assert payload["items"] == []
    assert payload["wallets"] == []
    assert payload["total"] == 0
    assert payload["page"] == 1
    assert payload["page_size"] == 50
    assert payload["has_more"] is False
    assert payload["sort"] == [{"column": "score", "direction": "desc"}]
    assert payload["filter"] == {"search": "0x", "preset": "tracked"}


def test_query_positions_page_delegates_to_runtime(monkeypatch) -> None:
    monkeypatch.setattr(gui_main, "WalletCopyRuntime", _FakeRuntime)
    bus = _FakeBus()
    controller = gui_main._WalletCopyRuntimeController(bus=bus, wallet_copy_payload={"enabled": True})

    payload = controller.query_positions_page(
        {"page": 2, "page_size": 100, "sort": [{"column": "opened_at", "direction": "desc"}], "filter": {"search": "m1", "preset": "open"}}
    )

    assert payload["items"] == [{"market_id": "m1"}]
    assert payload["positions"] == [{"market_id": "m1"}]
    assert payload["page"] == 2
    assert payload["page_size"] == 100
    assert payload["sort"] == [{"column": "opened_at", "direction": "desc"}]
    assert payload["filter"] == {"search": "m1", "preset": "open"}


def test_run_loop_publishes_error_status_when_runtime_crashes(monkeypatch) -> None:
    monkeypatch.setattr(gui_main, "WalletCopyRuntime", _FakeRuntimeCrash)
    bus = _FakeBus()
    controller = gui_main._WalletCopyRuntimeController(bus=bus, wallet_copy_payload={"enabled": True})

    controller._run_loop()

    assert any(event == "LOG_LINE" and payload.get("level") == "error" for event, payload in bus.events)
    assert any(
        event == "WALLET_COPY_RUNTIME_STATUS"
        and payload.get("state") == "ERROR"
        and payload.get("reason") == "boom"
        for event, payload in bus.events
    )


def test_run_loop_publishes_timeout_reason_for_ui(monkeypatch) -> None:
    monkeypatch.setattr(gui_main, "WalletCopyRuntime", _FakeRuntimeDuneTimeout)
    bus = _FakeBus()
    controller = gui_main._WalletCopyRuntimeController(bus=bus, wallet_copy_payload={"enabled": True})

    controller._run_loop()

    assert any(
        event == "WALLET_COPY_RUNTIME_STATUS"
        and payload.get("state") == "ERROR"
        and payload.get("reason") == "Dune query 7314424 failed after 3 attempts"
        for event, payload in bus.events
    )
