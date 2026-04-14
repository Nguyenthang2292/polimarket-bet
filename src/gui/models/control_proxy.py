from __future__ import annotations

from typing import Any

from src.config import settings
from src.control.circuit_breaker import CircuitBreaker
from src.control.kill_switch import KillSwitch
from src.gui.models.config_store import ControlConfigStore


class ControlProxy:
    def __init__(
        self,
        kill_switch: KillSwitch | None = None,
        circuit_breaker: CircuitBreaker | None = None,
        config_store: ControlConfigStore | None = None,
    ) -> None:
        self._ks = kill_switch or KillSwitch()
        self._cb = circuit_breaker or CircuitBreaker()
        self._store = config_store or ControlConfigStore()
        self._load_persisted()

    def _load_persisted(self) -> None:
        data = self._store.load()
        dry_run_was_enabled = bool(data.get("dry_run", False))
        settings.risk_profile = data["risk_profile"]  # type: ignore[assignment]
        settings.dry_run = False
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
        settings.tp_pos_enabled = bool(data.get("tp_pos_enabled", False))
        settings.tp_pos_target_pct = self._normalize_float(
            data.get("tp_pos_target_pct"),
            default=120.0,
            minimum=0.1,
            maximum=1000.0,
        )
        settings.tp_pos_slippage_pct = self._normalize_float(
            data.get("tp_pos_slippage_pct"),
            default=2.0,
            minimum=0.0,
            maximum=100.0,
        )
        settings.tp_pos_scan_interval_sec = self._normalize_int(
            data.get("tp_pos_scan_interval_sec"),
            default=5,
            minimum=1,
            maximum=300,
        )
        settings.tp_pos_retry_max = self._normalize_int(
            data.get("tp_pos_retry_max"),
            default=3,
            minimum=1,
            maximum=20,
        )
        settings.tp_pos_retry_backoff_sec = self._normalize_float(
            data.get("tp_pos_retry_backoff_sec"),
            default=1.0,
            minimum=0.1,
            maximum=60.0,
        )
        settings.tp_pos_fast_scan_interval_ms = self._normalize_int(
            data.get("tp_pos_fast_scan_interval_ms"),
            default=250,
            minimum=100,
            maximum=3000,
        )
        settings.tp_pos_degraded_alert_sec = self._normalize_float(
            data.get("tp_pos_degraded_alert_sec"),
            default=60.0,
            minimum=5.0,
            maximum=3600.0,
        )
        settings.tp_pos_allow_stale_quote_close = bool(data.get("tp_pos_allow_stale_quote_close", True))
        if dry_run_was_enabled:
            self._persist()

    def _persist(self) -> None:
        self._store.save(
            {
                "risk_profile": settings.risk_profile,
                "dry_run": False,
                "martingale_enabled": settings.martingale_enabled,
                "paper_mode": settings.paper_mode,
                "martingale_strategy": settings.martingale_strategy,
                "sports_max_horizon_hours": settings.sports_max_horizon_hours,
                "live_orders_refresh_sec": settings.live_orders_refresh_sec,
                "maker_repost_timeout_sec": settings.maker_repost_timeout_sec,
                "maker_reprice_ticks": settings.maker_reprice_ticks,
                "tp_pos_enabled": settings.tp_pos_enabled,
                "tp_pos_target_pct": settings.tp_pos_target_pct,
                "tp_pos_slippage_pct": settings.tp_pos_slippage_pct,
                "tp_pos_scan_interval_sec": settings.tp_pos_scan_interval_sec,
                "tp_pos_retry_max": settings.tp_pos_retry_max,
                "tp_pos_retry_backoff_sec": settings.tp_pos_retry_backoff_sec,
                "tp_pos_fast_scan_interval_ms": settings.tp_pos_fast_scan_interval_ms,
                "tp_pos_degraded_alert_sec": settings.tp_pos_degraded_alert_sec,
                "tp_pos_allow_stale_quote_close": settings.tp_pos_allow_stale_quote_close,
            }
        )

    def activate_kill_switch(self) -> None:
        self._ks.activate()

    def kill_switch_active(self) -> bool:
        return self._ks.is_active()

    def circuit_breaker_state(self) -> dict[str, Any]:
        return {
            "state": self._cb.state.value,
            "failures": self._cb.failures,
            "threshold": self._cb.failure_threshold,
        }

    def reset_circuit_breaker(self) -> None:
        self._cb.record_success()

    def set_risk_profile(self, value: str) -> None:
        settings.risk_profile = value  # type: ignore[assignment]
        self._persist()

    def set_dry_run(self, value: bool) -> None:
        _ = value
        settings.dry_run = False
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

    def get_take_profit_positions_config(self) -> dict[str, bool | float | int]:
        return {
            "tp_pos_enabled": bool(settings.tp_pos_enabled),
            "tp_pos_target_pct": float(settings.tp_pos_target_pct),
            "tp_pos_slippage_pct": float(settings.tp_pos_slippage_pct),
            "tp_pos_scan_interval_sec": int(settings.tp_pos_scan_interval_sec),
            "tp_pos_retry_max": int(settings.tp_pos_retry_max),
            "tp_pos_retry_backoff_sec": float(settings.tp_pos_retry_backoff_sec),
            "tp_pos_fast_scan_interval_ms": int(settings.tp_pos_fast_scan_interval_ms),
            "tp_pos_degraded_alert_sec": float(settings.tp_pos_degraded_alert_sec),
            "tp_pos_allow_stale_quote_close": bool(settings.tp_pos_allow_stale_quote_close),
        }

    def apply_take_profit_positions_config(
        self,
        *,
        enabled: bool | None = None,
        target_pct: float | None = None,
        slippage_pct: float | None = None,
        scan_interval_sec: int | None = None,
        retry_max: int | None = None,
        retry_backoff_sec: float | None = None,
        fast_scan_interval_ms: int | None = None,
        degraded_alert_sec: float | None = None,
        allow_stale_quote_close: bool | None = None,
    ) -> dict[str, bool | float | int]:
        if enabled is not None:
            settings.tp_pos_enabled = bool(enabled)
        if target_pct is not None:
            settings.tp_pos_target_pct = self._normalize_float(
                target_pct,
                default=120.0,
                minimum=0.1,
                maximum=1000.0,
            )
        if slippage_pct is not None:
            settings.tp_pos_slippage_pct = self._normalize_float(
                slippage_pct,
                default=2.0,
                minimum=0.0,
                maximum=100.0,
            )
        if scan_interval_sec is not None:
            settings.tp_pos_scan_interval_sec = self._normalize_int(
                scan_interval_sec,
                default=5,
                minimum=1,
                maximum=300,
            )
        if retry_max is not None:
            settings.tp_pos_retry_max = self._normalize_int(
                retry_max,
                default=3,
                minimum=1,
                maximum=20,
            )
        if retry_backoff_sec is not None:
            settings.tp_pos_retry_backoff_sec = self._normalize_float(
                retry_backoff_sec,
                default=1.0,
                minimum=0.1,
                maximum=60.0,
            )
        if fast_scan_interval_ms is not None:
            settings.tp_pos_fast_scan_interval_ms = self._normalize_int(
                fast_scan_interval_ms,
                default=250,
                minimum=100,
                maximum=3000,
            )
        if degraded_alert_sec is not None:
            settings.tp_pos_degraded_alert_sec = self._normalize_float(
                degraded_alert_sec,
                default=60.0,
                minimum=5.0,
                maximum=3600.0,
            )
        if allow_stale_quote_close is not None:
            settings.tp_pos_allow_stale_quote_close = bool(allow_stale_quote_close)
        self._persist()
        return self.get_take_profit_positions_config()

    def set_tp_pos_enabled(self, value: bool) -> None:
        self.apply_take_profit_positions_config(enabled=value)

    def set_tp_pos_target_pct(self, value: float) -> None:
        self.apply_take_profit_positions_config(target_pct=value)

    def set_tp_pos_slippage_pct(self, value: float) -> None:
        self.apply_take_profit_positions_config(slippage_pct=value)

    def set_tp_pos_scan_interval_sec(self, value: int) -> None:
        self.apply_take_profit_positions_config(scan_interval_sec=value)

    def set_tp_pos_retry_max(self, value: int) -> None:
        self.apply_take_profit_positions_config(retry_max=value)

    def set_tp_pos_retry_backoff_sec(self, value: float) -> None:
        self.apply_take_profit_positions_config(retry_backoff_sec=value)

    def get_control_config(self) -> dict[str, Any]:
        return dict(self._store.load())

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

    @staticmethod
    def _normalize_float(
        value: Any,
        *,
        default: float,
        minimum: float,
        maximum: float | None = None,
    ) -> float:
        try:
            parsed = float(value)
        except (TypeError, ValueError):
            parsed = float(default)
        if parsed < minimum:
            parsed = minimum
        if maximum is not None and parsed > maximum:
            parsed = maximum
        return parsed
