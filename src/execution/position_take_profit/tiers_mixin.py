from __future__ import annotations

import logging
from typing import Any

from src.execution.position_take_profit.models import (
    DEFAULT_TP_TIERS,
    DUST_QTY,
    FixedTierConfig,
    TierConfig,
    TokenRuntime,
    TrailingTierConfig,
)

logger = logging.getLogger(__name__)


class PartialTpTiersMixin:
    """Partial take-profit tier logic.

    Provides _get_close_qty() and tier config loading for integration
    into PositionTakeProfitService.
    """

    def __init_tiers__(
        self: Any,
        *,
        parsed_tiers: list[TierConfig] | None = None,
    ) -> None:
        self._parsed_tiers: list[TierConfig] = list(
            parsed_tiers if parsed_tiers is not None else DEFAULT_TP_TIERS
        )
        self._tiers_active: bool = True

    def _load_tiers_from_payload(self: Any, payload: dict) -> list[TierConfig]:
        raw = payload.get("tp_tiers")
        if raw is None:
            return list(self._default_tiers())
        if not isinstance(raw, list):
            raise ValueError("tp_tiers must be a list")
        if not raw:
            raise ValueError("tp_tiers must have at least 2 entries")

        tiers: list[TierConfig] = []
        for item in raw:
            if not isinstance(item, dict):
                raise ValueError("tp_tiers entries must be objects")
            if "trailing" in item:
                t = item["trailing"]
                if not isinstance(t, dict):
                    raise ValueError("trailing tier must be an object")
                tiers.append(
                    TrailingTierConfig(
                        pullback_pct=float(t.get("pullback_pct", 10.0)),
                        floor_pct=float(t.get("floor_pct", 40.0)),
                    )
                )
            elif "at_pct" in item and "close_pct" in item:
                tiers.append(
                    FixedTierConfig(
                        at_pct=float(item["at_pct"]),
                        close_pct=float(item["close_pct"]),
                    )
                )
            else:
                raise ValueError("fixed tier must include at_pct and close_pct")

        self._validate_tiers(tiers)
        return tiers

    @staticmethod
    def _default_tiers() -> list[TierConfig]:
        return list(DEFAULT_TP_TIERS)

    @staticmethod
    def _validate_tiers(tiers: list[TierConfig]) -> None:
        if len(tiers) < 2:
            raise ValueError("tp_tiers must have at least 2 entries")

        trailing_count = 0
        seen_trailing = False
        fixed_close_sum = 0.0
        prev_at_pct: float | None = None

        for i, tier in enumerate(tiers):
            if isinstance(tier, TrailingTierConfig):
                trailing_count += 1
                seen_trailing = True
                if tier.pullback_pct <= 0:
                    raise ValueError(
                        f"Tier {i}: trailing.pullback_pct must be > 0, got {tier.pullback_pct}"
                    )
                if tier.floor_pct < 0:
                    raise ValueError(
                        f"Tier {i}: trailing.floor_pct must be >= 0, got {tier.floor_pct}"
                    )
            elif isinstance(tier, FixedTierConfig):
                if seen_trailing:
                    raise ValueError(
                        f"Tier {i}: fixed tier found after trailing tier - all fixed tiers must come first"
                    )
                if prev_at_pct is not None and tier.at_pct <= prev_at_pct:
                    raise ValueError(
                        f"Tier {i}: at_pct {tier.at_pct} must be > previous at_pct {prev_at_pct}"
                    )
                if tier.close_pct <= 0:
                    raise ValueError(
                        f"Tier {i}: close_pct must be > 0, got {tier.close_pct}"
                    )
                prev_at_pct = tier.at_pct
                fixed_close_sum += tier.close_pct

        if trailing_count > 1:
            raise ValueError(
                f"tp_tiers: exactly one trailing tier allowed, found {trailing_count}"
            )
        if trailing_count == 0:
            raise ValueError("tp_tiers: must have exactly one trailing tier at the end")
        if not isinstance(tiers[-1], TrailingTierConfig):
            raise ValueError("tp_tiers: the last entry must be a trailing tier")
        if fixed_close_sum > 100.0:
            raise ValueError(
                f"tp_tiers: sum of fixed close_pct ({fixed_close_sum:.1f}%) exceeds 100%"
            )

    def _tiers_have_override(self: Any) -> bool:
        return bool(getattr(self, "_tiers_active", False)) and bool(getattr(self, "_parsed_tiers", []))

    def _get_close_qty(
        self: Any,
        token_id: str,
        pnl_pct: float,
        net_qty: float,
    ) -> float | None:
        runtime = self._token_runtime.get(token_id)
        if runtime is None:
            return None

        tiers = self._parsed_tiers

        if runtime.tier_index >= len(tiers):
            return None

        current_tier = tiers[runtime.tier_index]

        if isinstance(current_tier, FixedTierConfig):
            if pnl_pct < current_tier.at_pct:
                return None
            qty = runtime.original_qty * (current_tier.close_pct / 100.0)
            return max(qty, 0.0)

        if isinstance(current_tier, TrailingTierConfig):
            runtime.trailing_active = True
            # Only advance peak when idle — prevents pullback deactivation during retries
            if runtime.state == "IDLE" and (runtime.peak_pnl_pct is None or pnl_pct > runtime.peak_pnl_pct):
                runtime.peak_pnl_pct = pnl_pct

            pullback_triggered = (
                runtime.peak_pnl_pct is not None
                and pnl_pct <= runtime.peak_pnl_pct - current_tier.pullback_pct
            )
            above_floor = pnl_pct >= current_tier.floor_pct

            if pullback_triggered and above_floor:
                return max(net_qty, 0.0)
            return None

        return None
