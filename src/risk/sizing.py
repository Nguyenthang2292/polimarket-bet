from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class KellySizingResult:
    stake: float
    side: str
    token_price: float
    win_prob: float
    full_kelly_fraction: float
    adjusted_fraction: float
    effective_cap_pct: float
    capped: bool
    fallback_used: bool
    fallback_stake: float | None = None
    fallback_reason: str | None = None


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

    def compute_side_aware_kelly(
        self,
        *,
        bankroll: float,
        side: str,
        token_price: float,
        win_prob: float,
        kelly_fraction: float,
        profile_cap_pct: float,
        hard_cap_pct: float,
    ) -> KellySizingResult:
        if side not in ("YES", "NO"):
            return KellySizingResult(
                stake=0.0,
                side=side,
                token_price=token_price,
                win_prob=win_prob,
                full_kelly_fraction=0.0,
                adjusted_fraction=0.0,
                effective_cap_pct=0.0,
                capped=False,
                fallback_used=True,
                fallback_reason="invalid_side",
            )
        if bankroll <= 0:
            return KellySizingResult(
                stake=0.0,
                side=side,
                token_price=token_price,
                win_prob=win_prob,
                full_kelly_fraction=0.0,
                adjusted_fraction=0.0,
                effective_cap_pct=0.0,
                capped=False,
                fallback_used=True,
                fallback_reason="invalid_bankroll",
            )
        if not (0.0 < token_price < 1.0):
            return KellySizingResult(
                stake=0.0,
                side=side,
                token_price=token_price,
                win_prob=win_prob,
                full_kelly_fraction=0.0,
                adjusted_fraction=0.0,
                effective_cap_pct=0.0,
                capped=False,
                fallback_used=True,
                fallback_reason="invalid_token_price",
            )
        if not (0.0 <= win_prob <= 1.0):
            return KellySizingResult(
                stake=0.0,
                side=side,
                token_price=token_price,
                win_prob=win_prob,
                full_kelly_fraction=0.0,
                adjusted_fraction=0.0,
                effective_cap_pct=0.0,
                capped=False,
                fallback_used=True,
                fallback_reason="invalid_win_prob",
            )
        if not (0.0 < kelly_fraction <= 1.0):
            return KellySizingResult(
                stake=0.0,
                side=side,
                token_price=token_price,
                win_prob=win_prob,
                full_kelly_fraction=0.0,
                adjusted_fraction=0.0,
                effective_cap_pct=0.0,
                capped=False,
                fallback_used=True,
                fallback_reason="invalid_kelly_fraction",
            )
        if profile_cap_pct < 0 or hard_cap_pct < 0:
            return KellySizingResult(
                stake=0.0,
                side=side,
                token_price=token_price,
                win_prob=win_prob,
                full_kelly_fraction=0.0,
                adjusted_fraction=0.0,
                effective_cap_pct=0.0,
                capped=False,
                fallback_used=True,
                fallback_reason="invalid_cap_pct",
            )

        b = (1.0 - token_price) / token_price
        if b <= 0:
            return KellySizingResult(
                stake=0.0,
                side=side,
                token_price=token_price,
                win_prob=win_prob,
                full_kelly_fraction=0.0,
                adjusted_fraction=0.0,
                effective_cap_pct=0.0,
                capped=False,
                fallback_used=True,
                fallback_reason="invalid_odds",
            )

        q = 1.0 - win_prob
        full_kelly = win_prob - (q / b)
        adjusted_fraction = full_kelly * kelly_fraction
        effective_cap_pct = min(hard_cap_pct, profile_cap_pct)
        effective_cap_fraction = effective_cap_pct / 100.0

        if full_kelly <= 0:
            return KellySizingResult(
                stake=0.0,
                side=side,
                token_price=token_price,
                win_prob=win_prob,
                full_kelly_fraction=full_kelly,
                adjusted_fraction=adjusted_fraction,
                effective_cap_pct=effective_cap_pct,
                capped=False,
                fallback_used=True,
                fallback_reason="non_positive_full_kelly",
            )

        final_fraction = min(adjusted_fraction, effective_cap_fraction)
        if final_fraction <= 0:
            return KellySizingResult(
                stake=0.0,
                side=side,
                token_price=token_price,
                win_prob=win_prob,
                full_kelly_fraction=full_kelly,
                adjusted_fraction=adjusted_fraction,
                effective_cap_pct=effective_cap_pct,
                capped=False,
                fallback_used=True,
                fallback_reason="non_positive_effective_fraction",
            )

        capped = adjusted_fraction > effective_cap_fraction
        stake = bankroll * final_fraction
        return KellySizingResult(
            stake=float(stake),
            side=side,
            token_price=token_price,
            win_prob=win_prob,
            full_kelly_fraction=full_kelly,
            adjusted_fraction=adjusted_fraction,
            effective_cap_pct=effective_cap_pct,
            capped=capped,
            fallback_used=False,
        )
