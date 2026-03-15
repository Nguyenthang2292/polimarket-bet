from __future__ import annotations

from dataclasses import dataclass

from src.db.models import RiskProfileConfig


@dataclass
class RiskGateResult:
    approved: bool
    rejection_reason: str = ""


class RiskGate:
    def __init__(self, max_spread: float = 0.05, min_liquidity: float = 10_000) -> None:
        self.max_spread = max_spread
        self.min_liquidity = min_liquidity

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
