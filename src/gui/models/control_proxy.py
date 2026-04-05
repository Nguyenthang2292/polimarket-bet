from __future__ import annotations

from typing import Any, TYPE_CHECKING

from src.config import settings
from src.control.circuit_breaker import CircuitBreaker
from src.control.kill_switch import KillSwitch
from src.gui.models.config_store import ControlConfigStore

if TYPE_CHECKING:
    from src.execution.take_profit_monitor import TakeProfitMonitor


class ControlProxy:
    def __init__(
        self,
        kill_switch: KillSwitch | None = None,
        circuit_breaker: CircuitBreaker | None = None,
        config_store: ControlConfigStore | None = None,
        take_profit_monitor: TakeProfitMonitor | None = None,
    ) -> None:
        self._ks = kill_switch or KillSwitch()
        self._cb = circuit_breaker or CircuitBreaker()
        self._store = config_store or ControlConfigStore()
        self._tp_monitor = take_profit_monitor
        self._load_persisted()

    def _load_persisted(self) -> None:
        data = self._store.load()
        settings.risk_profile = data["risk_profile"]  # type: ignore[assignment]
        settings.dry_run = bool(data["dry_run"])
        settings.martingale_enabled = bool(data["martingale_enabled"])
        settings.paper_mode = bool(data["paper_mode"])
        settings.martingale_strategy = str(data["martingale_strategy"])
        settings.sports_max_horizon_hours = self._normalize_int(
            data.get("sports_max_horizon_hours"),
            default=24,
            minimum=1,
            maximum=720,
        )
        settings.live_orders_refresh_sec = self._normalize_int(
            data.get("live_orders_refresh_sec"),
            default=5,
            minimum=1,
            maximum=300,
        )
        settings.maker_repost_timeout_sec = self._normalize_int(
            data.get("maker_repost_timeout_sec"),
            default=60,
            minimum=5,
            maximum=3600,
        )
        settings.maker_reprice_ticks = self._normalize_int(
            data.get("maker_reprice_ticks"),
            default=2,
            minimum=0,
            maximum=20,
        )

    def _persist(self) -> None:
        self._store.save(
            {
                "risk_profile": settings.risk_profile,
                "dry_run": settings.dry_run,
                "martingale_enabled": settings.martingale_enabled,
                "paper_mode": settings.paper_mode,
                "martingale_strategy": settings.martingale_strategy,
                "sports_max_horizon_hours": settings.sports_max_horizon_hours,
                "live_orders_refresh_sec": settings.live_orders_refresh_sec,
                "maker_repost_timeout_sec": settings.maker_repost_timeout_sec,
                "maker_reprice_ticks": settings.maker_reprice_ticks,
            }
        )

    def activate_kill_switch(self) -> None:
        self._ks.activate()

    def kill_switch_active(self) -> bool:
        return self._ks.is_active()

    def circuit_breaker_state(self) -> dict[str, Any]:
        return {
            "state": self._cb.state.value,
            "failures": self._cb._failures,
            "threshold": self._cb.failure_threshold,
        }

    def reset_circuit_breaker(self) -> None:
        self._cb.record_success()

    def set_risk_profile(self, value: str) -> None:
        settings.risk_profile = value  # type: ignore[assignment]
        self._persist()

    def set_dry_run(self, value: bool) -> None:
        settings.dry_run = value
        self._persist()

    def set_martingale_enabled(self, value: bool) -> None:
        settings.martingale_enabled = value
        self._persist()

    def set_martingale_strategy(self, value: str) -> None:
        settings.martingale_strategy = value
        self._persist()

    def set_paper_mode(self, value: bool) -> None:
        settings.paper_mode = value
        self._persist()

    def set_sports_max_horizon_hours(self, value: int) -> None:
        settings.sports_max_horizon_hours = self._normalize_int(value, default=24, minimum=1, maximum=720)
        self._persist()

    def set_live_orders_refresh_sec(self, value: int) -> None:
        settings.live_orders_refresh_sec = self._normalize_int(value, default=5, minimum=1, maximum=300)
        self._persist()

    def set_maker_repost_timeout_sec(self, value: int) -> None:
        settings.maker_repost_timeout_sec = self._normalize_int(value, default=60, minimum=5, maximum=3600)
        self._persist()

    def set_maker_reprice_ticks(self, value: int) -> None:
        settings.maker_reprice_ticks = self._normalize_int(value, default=2, minimum=0, maximum=20)
        self._persist()

    def set_iching_filter_enabled(self, value: bool) -> None:
        # Explicitly in-memory only: restart falls back to .env value.
        settings.iching_filter_enabled = value

    def set_take_profit_enabled(self, value: bool) -> None:
        if self._tp_monitor is not None:
            self._tp_monitor.set_enabled(value)

    def set_take_profit_pct(self, value: float) -> None:
        if self._tp_monitor is not None:
            self._tp_monitor.set_target_pct(value)

    def get_take_profit_state(self) -> dict[str, float | bool | None]:
        if self._tp_monitor is None:
            return {"enabled": False, "target_pct": 10.0, "baseline": None}
        return {
            "enabled": self._tp_monitor.is_enabled,
            "target_pct": self._tp_monitor.target_pct,
            "baseline": self._tp_monitor.tp_baseline,
        }

    @staticmethod
    def _normalize_int(
        value: Any,
        *,
        default: int,
        minimum: int,
        maximum: int | None = None,
    ) -> int:
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            parsed = int(default)
        if parsed < minimum:
            parsed = minimum
        if maximum is not None and parsed > maximum:
            parsed = maximum
        return parsed
