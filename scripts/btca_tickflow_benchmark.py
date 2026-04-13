from __future__ import annotations

import argparse
import asyncio
import importlib
import json
import statistics
import sys
import tempfile
import time
import types
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import yaml


@dataclass(slots=True)
class TickFlowBenchmarkMetrics:
    label: str
    repo_root: str
    iterations: int
    warmup: int
    candidate_count: int
    mean_tick_ms: float
    p95_tick_ms: float
    min_tick_ms: float
    max_tick_ms: float
    events_per_tick_mean: float


class _FakeDPG:
    def get_value(self, _tag: str) -> object:
        return ""

    def set_value(self, _tag: str, _value: object) -> None:
        return None

    def does_item_exist(self, _tag: str) -> bool:
        return False

    def configure_item(self, _tag: str, **_kwargs: object) -> None:
        return None


class _FakeState:
    def __init__(self) -> None:
        self.status = "IDLE"
        self.active_position: dict[str, Any] | None = None
        self.unresolved_positions: list[dict[str, Any]] = []
        self.unresolved_version = 1


class _FakeSessionManager:
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        _ = (args, kwargs)
        self._state = _FakeState()

    def get_state(self) -> _FakeState:
        return self._state

    def start_session(self, capital: float, tp_pct: float, sl_pct: float, *, config_snapshot: Any = None) -> None:
        _ = (capital, tp_pct, sl_pct, config_snapshot)
        self._state.status = "RUNNING"

    def stop_session(self, reason: str) -> None:
        _ = reason
        self._state.status = "STOPPED"

    def set_active_position(self, payload: dict[str, Any]) -> None:
        self._state.active_position = dict(payload)

    def clear_active_position(self) -> None:
        self._state.active_position = None

    def append_unresolved_position(self, payload: dict[str, Any], *, max_queue: int = 100) -> bool:
        _ = max_queue
        self._state.unresolved_positions.append(dict(payload))
        return True

    def set_unresolved_positions(self, payloads: list[dict[str, Any]], *, version: int | None = None) -> None:
        self._state.unresolved_positions = [dict(item) for item in payloads]
        if version is not None:
            self._state.unresolved_version = int(version)

    def on_trade_result(self, pnl_usdc: float) -> None:
        _ = pnl_usdc
        return None


class _FakeSignalEngine:
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        _ = (args, kwargs)

    def on_trade_result(self, *, won: bool, signal_direction: str) -> None:
        _ = (won, signal_direction)
        return None

    def update_weights(self, _weights: dict[str, float]) -> None:
        return None


class _FakeBus:
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        _ = (args, kwargs)
        self._event_count = 0

    def publish(self, _topic: str, _payload: Any) -> None:
        self._event_count += 1

    def drain_count(self) -> int:
        count = self._event_count
        self._event_count = 0
        return count


class _FakeMarketFinder:
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        _ = (args, kwargs)
        self.last_cycle_stats: dict[str, Any] = {
            "gamma_markets": 60,
            "parsed_markets": 50,
            "reject_counts": {"liquidity": 5, "closing_window": 5},
        }

    async def find_symbol_candidates(self) -> list[Any]:
        now = datetime.now(timezone.utc)
        markets: list[Any] = []
        for idx in range(50):
            markets.append(
                SimpleNamespace(
                    market_id=f"m-{idx}",
                    question=f"BTC market {idx}",
                    yes_price=0.7,
                    no_price=0.3,
                    yes_ratio_pct=70.0,
                    liquidity=5000.0,
                    closes_at=now + timedelta(minutes=30),
                    yes_token=f"yes-{idx}",
                    no_token=f"no-{idx}",
                    asset_code="BTC",
                    ccxt_symbol=f"BTC/USDT:{idx}",
                )
            )
        return markets


class _FakeCandidateSelector:
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        _ = (args, kwargs)
        self.last_engines: dict[str, Any] = {}
        self.last_ccxt_errors = 0
        self.last_symbol_signals: list[dict[str, Any]] = []

    async def select_best_opportunity(self, markets: list[Any]) -> Any:
        market = markets[0]
        signal = SimpleNamespace(
            direction="UP",
            score=82,
            breakdown={"rsi": 18.5, "ema_cross": 20.0, "volume": 16.0},
        )
        return SimpleNamespace(symbol=str(market.ccxt_symbol), market=market, signal=signal, score=82)


class _FakeExecutor:
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        _ = (args, kwargs)

    def update_config(self, _config: Any) -> None:
        return None

    async def place_order(self, **_kwargs: Any) -> Any:
        return None

    async def cancel_all(self) -> None:
        return None

    async def get_position_result(self, _position: Any) -> Any:
        return None


class _FakeAutoMLOrchestrator:
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        _ = (args, kwargs)

    def heartbeat(self, _now: datetime) -> None:
        return None

    def is_entry_locked(self) -> bool:
        return False

    def on_session_started(self) -> None:
        return None

    def on_session_stopped(self) -> None:
        return None


def _install_dearpygui_stub() -> None:
    package = types.ModuleType("dearpygui")
    module = types.ModuleType("dearpygui.dearpygui")
    fake = _FakeDPG()
    setattr(module, "get_value", fake.get_value)
    setattr(module, "set_value", fake.set_value)
    setattr(module, "does_item_exist", fake.does_item_exist)
    setattr(module, "configure_item", fake.configure_item)
    sys.modules["dearpygui"] = package
    sys.modules["dearpygui.dearpygui"] = module


def _import_panel_module(repo_root: Path) -> Any:
    _install_dearpygui_stub()
    sys.path.insert(0, str(repo_root))
    return importlib.import_module("src.gui.panels.btc_auto")


def _patch_panel_dependencies(panel_module: Any) -> None:
    panel_module.AppEventBus = _FakeBus
    panel_module.BTCSessionManager = _FakeSessionManager
    panel_module.BTCSignalEngine = _FakeSignalEngine
    panel_module.BTCMarketFinder = _FakeMarketFinder
    panel_module.BTCExecutor = _FakeExecutor
    if hasattr(panel_module, "CandidateSelector"):
        panel_module.CandidateSelector = _FakeCandidateSelector
    if hasattr(panel_module, "AutoMLOrchestrator"):
        panel_module.AutoMLOrchestrator = _FakeAutoMLOrchestrator
    if hasattr(panel_module, "AutoMLRuntimeState"):
        panel_module.AutoMLRuntimeState = lambda **kwargs: SimpleNamespace(**kwargs)


async def _run_ticks(panel: Any, *, iterations: int, warmup: int) -> tuple[list[float], list[int]]:
    for _ in range(max(0, warmup)):
        await panel._tick()
        if hasattr(panel._bus, "drain_count"):
            panel._bus.drain_count()

    durations_ms: list[float] = []
    events_per_tick: list[int] = []
    for _ in range(max(1, iterations)):
        start = time.perf_counter()
        await panel._tick()
        elapsed = (time.perf_counter() - start) * 1000.0
        durations_ms.append(elapsed)
        if hasattr(panel._bus, "drain_count"):
            events_per_tick.append(int(panel._bus.drain_count()))
        else:
            events_per_tick.append(0)
    return durations_ms, events_per_tick


def run_benchmark(repo_root: Path, *, label: str, iterations: int, warmup: int) -> TickFlowBenchmarkMetrics:
    panel_module = _import_panel_module(repo_root)
    _patch_panel_dependencies(panel_module)

    with tempfile.TemporaryDirectory(prefix="btca-tickflow-bench-") as tmp_dir:
        cfg_path = Path(tmp_dir) / "control_config.yaml"
        cfg_path.write_text(yaml.safe_dump({"btc_auto": {"enabled": False}}), encoding="utf-8")

        panel = panel_module.BTCAutoPanel(_FakeBus(), control_config_path=cfg_path)

        panel._session_manager.start_session(capital=100.0, tp_pct=10.0, sl_pct=15.0, config_snapshot=None)
        panel._market_finder = _FakeMarketFinder()
        panel._candidate_selector = _FakeCandidateSelector()
        panel._executor = _FakeExecutor()

        # Keep ratio gate strict so each tick executes candidate flow and exits before placing orders.
        panel._config.entry.poly_ratio_min = 45.0
        panel._config.entry.poly_ratio_max = 60.0

        durations_ms, events_per_tick = asyncio.run(
            _run_ticks(panel, iterations=max(1, iterations), warmup=max(0, warmup))
        )

    p95 = statistics.quantiles(durations_ms, n=100, method="inclusive")[94] if len(durations_ms) > 1 else durations_ms[0]
    return TickFlowBenchmarkMetrics(
        label=label,
        repo_root=str(repo_root),
        iterations=max(1, iterations),
        warmup=max(0, warmup),
        candidate_count=50,
        mean_tick_ms=float(statistics.fmean(durations_ms)),
        p95_tick_ms=float(p95),
        min_tick_ms=float(min(durations_ms)),
        max_tick_ms=float(max(durations_ms)),
        events_per_tick_mean=float(statistics.fmean(events_per_tick)),
    )


def _render_markdown(metrics: TickFlowBenchmarkMetrics) -> str:
    generated_at = datetime.now(timezone.utc).isoformat()
    return "\n".join(
        [
            f"# BTCA Tick Flow Benchmark ({metrics.label})",
            "",
            f"- generated_at_utc: `{generated_at}`",
            f"- repo_root: `{metrics.repo_root}`",
            "- fixture: 1 panel, session RUNNING, 50 candidates/tick, ratio-gate skip path",
            "",
            "## Metrics",
            "",
            f"- iterations: `{metrics.iterations}`",
            f"- warmup: `{metrics.warmup}`",
            f"- candidate_count: `{metrics.candidate_count}`",
            f"- mean_tick_ms: `{metrics.mean_tick_ms:.6f}`",
            f"- p95_tick_ms: `{metrics.p95_tick_ms:.6f}`",
            f"- min_tick_ms: `{metrics.min_tick_ms:.6f}`",
            f"- max_tick_ms: `{metrics.max_tick_ms:.6f}`",
            f"- events_per_tick_mean: `{metrics.events_per_tick_mean:.3f}`",
            "",
        ]
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-root", type=Path, required=True)
    parser.add_argument("--label", type=str, required=True)
    parser.add_argument("--iterations", type=int, default=300)
    parser.add_argument("--warmup", type=int, default=50)
    parser.add_argument("--json-out", type=Path, required=True)
    parser.add_argument("--md-out", type=Path, required=True)
    args = parser.parse_args()

    metrics = run_benchmark(
        args.repo_root.resolve(),
        label=str(args.label),
        iterations=max(1, int(args.iterations)),
        warmup=max(0, int(args.warmup)),
    )

    args.json_out.parent.mkdir(parents=True, exist_ok=True)
    args.md_out.parent.mkdir(parents=True, exist_ok=True)
    args.json_out.write_text(json.dumps(asdict(metrics), indent=2), encoding="utf-8")
    args.md_out.write_text(_render_markdown(metrics), encoding="utf-8")

    print(json.dumps(asdict(metrics), indent=2))
    print(f"json_report={args.json_out}")
    print(f"md_report={args.md_out}")


if __name__ == "__main__":
    main()
