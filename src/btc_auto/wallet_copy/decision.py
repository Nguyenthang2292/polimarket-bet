from __future__ import annotations

import logging
from copy import deepcopy
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Literal

LOGGER = logging.getLogger(__name__)

from src.btc_auto import BTCAutoConfig, SignalResult
from src.btc_auto.executor import BTCExecutor, Position

from .balance_fetcher import BalanceFetcher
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
    source_bankroll: float,
    our_bankroll: float,
    wallet_score: float,
    config: WalletCopyConfig,
) -> float:
    safe_source_stake = max(float(source_stake), 0.0)
    safe_source_bankroll = max(float(source_bankroll), 0.0)
    safe_our_bankroll = max(float(our_bankroll), 0.0)
    min_bet_usdc = float(config.sizing.min_bet_usdc)

    if safe_source_bankroll > 0.0:
        source_position_pct = safe_source_stake / safe_source_bankroll
        position_pct = min(source_position_pct, 1.0)
        source_position_pct_capped = source_position_pct > 1.0
        if source_position_pct_capped:
            LOGGER.warning(
                "wallet_copy_source_position_pct_capped",
                extra={
                    "source_stake_usdc": round(safe_source_stake, 2),
                    "source_bankroll_usdc": round(safe_source_bankroll, 2),
                    "source_position_pct_pct_raw": round(source_position_pct * 100.0, 2),
                    "source_position_pct_pct_capped": 100.0,
                },
            )
    else:
        position_pct = 0.0
        source_position_pct_capped = False

    raw_stake = position_pct * safe_our_bankroll
    capped = min(raw_stake, float(config.sizing.max_single_bet_usdc), safe_our_bankroll)
    final = max(min_bet_usdc, capped)
    min_bet_override_applied = capped < min_bet_usdc
    if min_bet_override_applied:
        LOGGER.info(
            "wallet_copy_min_bet_override_applied",
            extra={
                "raw_stake_usdc": round(raw_stake, 6),
                "capped_stake_usdc": round(capped, 6),
                "min_bet_usdc": round(min_bet_usdc, 6),
                "final_stake_usdc": round(final, 6),
                "position_pct_pct": round(position_pct * 100.0, 4),
            },
        )
    LOGGER.info(
        "wallet_copy_stake_computed",
        extra={
            "source_stake_usdc": round(safe_source_stake, 2),
            "source_bankroll_usdc": round(safe_source_bankroll, 2),
            "position_pct_pct": round(position_pct * 100.0, 2),
            "our_bankroll_usdc": round(safe_our_bankroll, 2),
            "raw_stake_usdc": round(raw_stake, 2),
            "final_stake_usdc": round(final, 2),
            "wallet_score": round(wallet_score, 1),
            "source_position_pct_capped": source_position_pct_capped,
            "min_bet_override_applied": min_bet_override_applied,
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
        balance_fetcher: BalanceFetcher,
        our_funder_address: str,
    ) -> None:
        self._executor = executor
        self._config = config
        self._balance_fetcher = balance_fetcher
        self._our_funder_address = str(our_funder_address or "").strip()
        self._last_skip_context: dict[str, Any] | None = None

    async def decide_and_execute(
        self,
        *,
        event: NewPositionEvent,
        session: Any,
    ) -> Position | None:
        self._last_skip_context = None
        source_bankroll = await self._safe_get_balance(event.wallet_address)
        if source_bankroll is None:
            LOGGER.warning(
                "wallet_copy_source_balance_fetch_failed",
                extra={"wallet": str(event.wallet_address), "market_id": str(event.market_id)},
            )
            self._last_skip_context = {
                "reason": "source_balance_fetch_failed",
                "wallet": str(event.wallet_address),
                "market_id": str(event.market_id),
            }
            return None

        if not self._our_funder_address:
            LOGGER.warning("wallet_copy_our_funder_address_missing")
            self._last_skip_context = {
                "reason": "our_funder_address_missing",
                "market_id": str(event.market_id),
            }
            return None

        our_bankroll = await self._safe_get_balance(self._our_funder_address)
        if our_bankroll is None:
            LOGGER.warning(
                "wallet_copy_our_balance_fetch_failed",
                extra={"wallet": self._our_funder_address, "market_id": str(event.market_id)},
            )
            self._last_skip_context = {
                "reason": "our_balance_fetch_failed",
                "wallet": self._our_funder_address,
                "market_id": str(event.market_id),
            }
            return None

        stake = compute_copy_stake(
            source_stake=event.size_usdc,
            source_bankroll=source_bankroll,
            our_bankroll=our_bankroll,
            wallet_score=event.wallet_score,
            config=self._config,
        )

        if our_bankroll < stake:
            LOGGER.warning(
                "wallet_copy_insufficient_balance_skip",
                extra={
                    "our_balance_usdc": round(our_bankroll, 2),
                    "required_stake_usdc": round(stake, 2),
                    "shortfall_usdc": round(stake - our_bankroll, 2),
                },
            )
            self._last_skip_context = {
                "reason": "insufficient_balance",
                "our_balance_usdc": round(our_bankroll, 2),
                "required_stake_usdc": round(stake, 2),
                "shortfall_usdc": round(stake - our_bankroll, 2),
            }
            return None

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

        return position

    def consume_last_skip_context(self) -> dict[str, Any] | None:
        current = self._last_skip_context
        self._last_skip_context = None
        return current

    async def _safe_get_balance(self, wallet_address: str) -> float | None:
        try:
            return await self._balance_fetcher.get_usdc_balance(wallet_address)
        except Exception as exc:
            LOGGER.warning(
                "wallet_copy_balance_fetch_unexpected_error",
                extra={"wallet": str(wallet_address), "error": str(exc)},
            )
            return None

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
