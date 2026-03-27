from __future__ import annotations

from typing import Any

from src.config import settings
from src.control.circuit_breaker import CircuitBreaker
from src.control.kill_switch import KillSwitch


class ControlProxy:
    def __init__(
        self,
        kill_switch: KillSwitch | None = None,
        circuit_breaker: CircuitBreaker | None = None,
    ) -> None:
        self._ks = kill_switch or KillSwitch()
        self._cb = circuit_breaker or CircuitBreaker()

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

    def set_dry_run(self, value: bool) -> None:
        settings.dry_run = value

    def set_martingale_enabled(self, value: bool) -> None:
        settings.martingale_enabled = value

    def set_martingale_strategy(self, value: str) -> None:
        settings.martingale_strategy = value

    def set_paper_mode(self, value: bool) -> None:
        settings.paper_mode = value
