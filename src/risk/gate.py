from __future__ import annotations

from dataclasses import dataclass

from src.config import settings
from src.db.models import RiskProfileConfig


@dataclass
class RiskGateResult:
    approved: bool
    rejection_reason: str = ""


class RiskGate:
    def __init__(self, max_spread: float = 0.05, min_liquidity: float | None = None) -> None:
        self.max_spread = max_spread
        configured_min_liquidity = (
            getattr(settings, "min_trade_liquidity", 10_000.0)
            if min_liquidity is None
            else min_liquidity
        )
        self.min_liquidity = max(float(configured_min_liquidity), 0.0)

    def evaluate(
        self,
        profile: RiskProfileConfig,
        current_open_positions: int,
        daily_loss_pct: float,
        spread: float,
        liquidity: float,
    ) -> RiskGateResult:
        if current_open_positions >= profile.max_open_positions:
            return RiskGateResult(False, f"max_open_positions={profile.max_open_positions} reached")

        if daily_loss_pct >= profile.max_loss_day_pct:
            return RiskGateResult(
                False,
                f"daily_loss={daily_loss_pct:.1f}% >= cap {profile.max_loss_day_pct}%",
            )

        if spread > self.max_spread:
            return RiskGateResult(False, f"spread={spread:.4f} > max {self.max_spread}")

        if liquidity < self.min_liquidity:
            return RiskGateResult(False, f"liquidity={liquidity:.0f} < min {self.min_liquidity}")

        return RiskGateResult(True)
