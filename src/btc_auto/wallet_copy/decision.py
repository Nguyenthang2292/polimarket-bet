from __future__ import annotations

import logging
from copy import deepcopy
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Literal

LOGGER = logging.getLogger(__name__)

from src.btc_auto import BTCAutoConfig, SignalResult
from src.btc_auto.executor import BTCExecutor, Position

from .models import BtcaLikeConfig, NewPositionEvent, WalletCopyConfig


def build_btca_config(btca_like: BtcaLikeConfig) -> BTCAutoConfig:
    config = BTCAutoConfig()
    config.enabled = True
    config.entry.execution_mode = "limit_gtc"
    config.sizing.mode = "fixed"
    config.sizing.fixed_amount_usdc = float(btca_like.min_bet_usdc)
    config.sizing.max_single_bet_usdc = float(btca_like.max_single_bet_usdc)
    config.session.tp_pct = 1000.0
    config.session.sl_pct = 99.9
    return config


def compute_copy_stake(
    *,
    source_stake: float,
    our_bankroll: float,
    wallet_score: float,
    config: WalletCopyConfig,
) -> float:
    base = float(config.sizing.base_copy_ratio)
    max_ratio = float(config.sizing.max_copy_ratio)

    normalized = min(max((float(wallet_score) - 70.0) / 30.0, 0.0), 1.0)
    copy_ratio = base + normalized * (max_ratio - base)

    raw_stake = float(source_stake) * copy_ratio
    capped = min(raw_stake, float(config.sizing.max_single_bet_usdc), float(our_bankroll))
    final = max(float(config.sizing.min_bet_usdc), capped)
    LOGGER.info(
        "wallet_copy_stake_computed",
        extra={
            "source_stake_usdc": round(source_stake, 2),
            "wallet_score": round(wallet_score, 1),
            "copy_ratio": round(copy_ratio, 3),
            "stake_usdc": round(final, 2),
        },
    )
    return final


@dataclass(slots=True)
class _SyntheticMarket:
    market_id: str
    yes_token: str
    no_token: str
    yes_price: float
    no_price: float
    closes_at: Any


class CopyTradeDecisionEngine:
    def __init__(
        self,
        *,
        executor: BTCExecutor,
        config: WalletCopyConfig,
    ) -> None:
        self._executor = executor
        self._config = config

    async def decide_and_execute(
        self,
        *,
        event: NewPositionEvent,
        session: Any,
        bankroll: float,
    ) -> Position | None:
        stake = compute_copy_stake(
            source_stake=event.size_usdc,
            our_bankroll=bankroll,
            wallet_score=event.wallet_score,
            config=self._config,
        )

        market = self._event_to_market_candidate(event)
        signal = self._make_copy_signal(event)

        original_config = self._snapshot_executor_config()
        self._apply_fixed_stake(stake)
        try:
            position = await self._executor.place_order(
                market=market,
                signal=signal,
                sizing_mode="fixed",
                session=session,
            )
        finally:
            self._restore_executor_config(original_config)

        if position is None:
            skip_info = self._executor.get_last_skip_info()
            return None if skip_info is not None else None
        return position

    def _event_to_market_candidate(self, event: NewPositionEvent) -> _SyntheticMarket:
        yes_price = float(event.entry_price if event.side == "YES" else 1.0 - event.entry_price)
        no_price = float(event.entry_price if event.side == "NO" else 1.0 - event.entry_price)
        yes_price = max(min(yes_price, 0.9999), 0.0001)
        no_price = max(min(no_price, 0.9999), 0.0001)

        closes_at = event.resolve_time or (event.detected_at + timedelta(hours=24))
        yes_token = event.token_id if event.side == "YES" else f"{event.token_id}:YES"
        no_token = event.token_id if event.side == "NO" else f"{event.token_id}:NO"

        return _SyntheticMarket(
            market_id=event.market_id,
            yes_token=yes_token,
            no_token=no_token,
            yes_price=yes_price,
            no_price=no_price,
            closes_at=closes_at,
        )

    @staticmethod
    def _make_copy_signal(event: NewPositionEvent) -> SignalResult:
        direction: Literal["UP", "DOWN", "NEUTRAL"] = "UP" if event.side == "YES" else "DOWN"
        score = int(max(min(round(event.wallet_score), 99), 1))
        return SignalResult(
            direction=direction,
            score=score,
            breakdown={"wallet_score": float(event.wallet_score)},
            timestamp=event.detected_at,
        )

    def _snapshot_executor_config(self) -> BTCAutoConfig | None:
        raw_config = getattr(self._executor, "_config", None)
        if raw_config is None:
            return None
        return deepcopy(raw_config)

    def _apply_fixed_stake(self, stake: float) -> None:
        raw_config = getattr(self._executor, "_config", None)
        if raw_config is None:
            return
        raw_config.sizing.fixed_amount_usdc = max(float(stake), float(self._config.sizing.min_bet_usdc))
        raw_config.sizing.max_single_bet_usdc = max(
            float(self._config.sizing.max_single_bet_usdc),
            raw_config.sizing.fixed_amount_usdc,
        )
        updater = getattr(self._executor, "update_config", None)
        if callable(updater):
            updater(raw_config)

    def _restore_executor_config(self, config: BTCAutoConfig | None) -> None:
        if config is None:
            return
        updater = getattr(self._executor, "update_config", None)
        if callable(updater):
            updater(config)

