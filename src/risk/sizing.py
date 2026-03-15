from __future__ import annotations


class PositionSizer:
    def compute_percent(
        self,
        bankroll: float,
        stake_pct: float,
        min_stake: float,
        max_stake: float,
    ) -> float:
        raw = bankroll * (stake_pct / 100.0)
        return float(max(min_stake, min(max_stake, raw)))

    def compute_kelly(
        self,
        bankroll: float,
        win_prob: float,
        odds: float,
        kelly_fraction: float,
        kelly_cap_pct: float,
    ) -> float:
        b = odds - 1
        q = 1 - win_prob
        full_kelly = (b * win_prob - q) / b if b > 0 else 0.0

        if full_kelly <= 0:
            return 0.0

        fractional = full_kelly * kelly_fraction
        cap = bankroll * (kelly_cap_pct / 100.0)
        return float(min(bankroll * fractional, cap))
