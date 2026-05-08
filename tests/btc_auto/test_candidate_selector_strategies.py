from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any

from src.btc_auto import BTCAutoConfig
from src.btc_auto.candidate_selector import CandidateSelector, StrategyOpportunity
from src.btc_auto.strategies.models import StrategyDecision
from src.btc_auto.strategies.pair_accumulator import PairAccumulatorState, PairAccumulatorStrategy
from src.btc_auto.strategies.smart_ape import SmartApePosition, SmartApeStrategy
from tests.btc_auto.conftest import make_market


class TestCandidateSelectorStrategies:
    def test_strategy_opportunity_creation(self) -> None:
        market = make_market()
        decision = StrategyDecision(
            strategy="smart_ape",
            direction="UP",
            outcome="YES",
            token_id="tok_yes",
            price=0.30,
            amount_usdc=100.0,
            score=70,
            confidence=0.55,
            priority=4,
            reason="test",
        )
        opp = StrategyOpportunity(market=market, decision=decision, fee_rate=0.02)
        assert opp.decision.strategy == "smart_ape"
        assert opp.market.market_id == "mkt_test_1"

    def test_config_defaults_all_disabled(self) -> None:
        cfg = BTCAutoConfig()
        assert cfg.realtime_feed.enabled is False
        assert cfg.pair_accumulator.enabled is False
        assert cfg.smart_ape.enabled is False
        assert cfg.smart_ape.mode == "shadow"
        assert cfg.adaptive_optimizer.enabled is False
        assert cfg.adaptive_optimizer.mode == "shadow"
        assert cfg.historical_kelly.enabled is False
        assert cfg.resilience.enabled is False

    def test_from_mapping_parses_all_new_configs(self) -> None:
        cfg = BTCAutoConfig.from_mapping({
            "enabled": True,
            "realtime_feed": {
                "enabled": True,
                "ws_url": "wss://example.com/ws",
                "clob_base_url": "https://clob.example",
                "rest_timeout_sec": 1.5,
                "max_reconnect_attempts": 5,
                "stale_after_sec": 10.0,
            },
            "pair_accumulator": {
                "enabled": True,
                "max_pair_cost": 0.96,
                "max_position_usdc": 1000.0,
            },
            "smart_ape": {
                "enabled": True,
                "mode": "confirm",
                "window_minutes": 3,
            },
            "adaptive_optimizer": {
                "enabled": True,
                "mode": "semi_auto",
            },
            "historical_kelly": {
                "enabled": True,
                "min_sample_size": 20,
            },
            "resilience": {
                "enabled": True,
                "max_order_usdc": 100.0,
            },
        })
        assert cfg.realtime_feed.enabled is True
        assert cfg.realtime_feed.ws_url == "wss://example.com/ws"
        assert cfg.realtime_feed.clob_base_url == "https://clob.example"
        assert cfg.realtime_feed.rest_timeout_sec == 1.5
        assert cfg.realtime_feed.max_reconnect_attempts == 5
        assert cfg.realtime_feed.stale_after_sec == 10.0
        assert cfg.pair_accumulator.enabled is True
        assert cfg.pair_accumulator.max_pair_cost == 0.96
        assert cfg.pair_accumulator.max_position_usdc == 1000.0
        assert cfg.smart_ape.enabled is True
        assert cfg.smart_ape.mode == "confirm"
        assert cfg.smart_ape.window_minutes == 3
        assert cfg.adaptive_optimizer.enabled is True
        assert cfg.adaptive_optimizer.mode == "semi_auto"
        assert cfg.historical_kelly.enabled is True
        assert cfg.historical_kelly.min_sample_size == 20
        assert cfg.resilience.enabled is True
        assert cfg.resilience.max_order_usdc == 100.0

    def test_config_roundtrip(self) -> None:
        cfg = BTCAutoConfig()
        d = cfg.as_dict()
        cfg2 = BTCAutoConfig.from_mapping(d)
        assert cfg2.realtime_feed.enabled == cfg.realtime_feed.enabled
        assert cfg2.realtime_feed.clob_base_url == cfg.realtime_feed.clob_base_url
        assert cfg2.realtime_feed.rest_timeout_sec == cfg.realtime_feed.rest_timeout_sec
        assert cfg2.pair_accumulator.max_pair_cost == cfg.pair_accumulator.max_pair_cost
        assert cfg2.smart_ape.mode == cfg.smart_ape.mode

    def test_pair_accumulator_selector_uses_stored_state(self) -> None:
        cfg = BTCAutoConfig.from_mapping(
            {
                "pair_accumulator": {
                    "enabled": True,
                    "max_pair_cost": 0.975,
                    "min_improvement": 0.001,
                },
                "smart_ape": {"enabled": False},
            }
        )
        market = make_market(market_id="mkt_pair_state", yes_price=0.45, no_price=0.45)
        strategy = PairAccumulatorStrategy(cfg.pair_accumulator)
        strategy.set_state(
            PairAccumulatorState(
                market_id=market.market_id,
                yes_token=str(market.yes_token),
                no_token=str(market.no_token),
                qty_yes=10.0,
                cost_yes=5.0,
                qty_no=10.0,
                cost_no=4.5,
            )
        )
        selector = CandidateSelector(
            config=cfg,
            signal_engine_factory=lambda _symbol: None,  # type: ignore[return-value]
            pair_accumulator=strategy,
        )

        opp = asyncio.run(selector._check_strategies(market, 0.02))

        assert opp is not None
        assert opp.decision.strategy == "pair_accumulator"
        assert opp.decision.metadata["pair_cost"] == 0.95

    def test_record_strategy_fill_updates_pair_accumulator_state(self) -> None:
        cfg = BTCAutoConfig.from_mapping({"pair_accumulator": {"enabled": True}})
        market = make_market(market_id="mkt_pair_fill", yes_price=0.45, no_price=0.48)
        strategy = PairAccumulatorStrategy(cfg.pair_accumulator)
        selector = CandidateSelector(
            config=cfg,
            signal_engine_factory=lambda _symbol: None,  # type: ignore[return-value]
            pair_accumulator=strategy,
        )
        decision = StrategyDecision(
            strategy="pair_accumulator",
            direction="NEUTRAL",
            outcome="YES",
            token_id=str(market.yes_token),
            price=0.45,
            amount_usdc=9.0,
            score=80,
            confidence=0.1,
            priority=2,
            reason="test",
        )
        selector.record_strategy_fill(
            StrategyOpportunity(market=market, decision=decision),
            type("Position", (), {"entry_price": 0.45, "amount_usdc": 4.5})(),
        )

        state = strategy.get_state(market)
        assert state is not None
        assert state.qty_yes == 10.0
        assert state.cost_yes == 4.5

    def test_smart_ape_selector_enforces_inferred_round_window(self) -> None:
        cfg = BTCAutoConfig.from_mapping(
            {
                "smart_ape": {
                    "enabled": True,
                    "mode": "active",
                    "window_minutes": 2,
                    "min_payout_ratio": 1.1,
                }
            }
        )
        strategy = SmartApeStrategy(cfg.smart_ape)
        selector = CandidateSelector(
            config=cfg,
            signal_engine_factory=lambda _symbol: None,  # type: ignore[return-value]
            smart_ape_strategy=strategy,
        )
        market = make_market(
            question="Bitcoin up or down in 15 min?",
            yes_price=0.30,
            no_price=0.35,
            closes_at=datetime.now(timezone.utc) + timedelta(minutes=1),
        )

        assert asyncio.run(selector._check_strategies(market, 0.02)) is None

    def test_smart_ape_selector_passes_existing_position_state(self) -> None:
        cfg = BTCAutoConfig.from_mapping(
            {
                "smart_ape": {
                    "enabled": True,
                    "mode": "active",
                    "window_minutes": 2,
                    "min_payout_ratio": 1.1,
                }
            }
        )
        strategy = SmartApeStrategy(cfg.smart_ape)
        market = make_market(
            market_id="mkt_smart_state",
            question="Bitcoin up or down in 15 min?",
            yes_price=0.30,
            no_price=0.35,
            closes_at=datetime.now(timezone.utc) + timedelta(minutes=14),
        )
        strategy.set_position(SmartApePosition(market_id=market.market_id, qty_yes=100.0, qty_no=10.0))
        selector = CandidateSelector(
            config=cfg,
            signal_engine_factory=lambda _symbol: None,  # type: ignore[return-value]
            smart_ape_strategy=strategy,
        )

        assert asyncio.run(selector._check_strategies(market, 0.02)) is None

    def test_strategy_selector_uses_realtime_snapshot_without_is_available_gate(self) -> None:
        cfg = BTCAutoConfig.from_mapping(
            {
                "smart_ape": {
                    "enabled": True,
                    "mode": "active",
                    "window_minutes": 2,
                    "min_payout_ratio": 1.1,
                },
                "pair_accumulator": {"enabled": False},
            }
        )
        market = make_market(
            market_id="mkt_feed_prices",
            question="Bitcoin up or down in 15 min?",
            yes_price=0.40,
            no_price=0.60,
            closes_at=datetime.now(timezone.utc) + timedelta(minutes=14),
        )

        class _FakeRealtimeFeed:
            called = False

            def is_available(self) -> bool:
                return False

            async def get_snapshot(self, market_id: str, yes_token: str, no_token: str) -> Any:
                _ = (market_id, yes_token, no_token)
                self.called = True
                return type(
                    "Snap",
                    (),
                    {"best_ask_yes": 0.22, "best_ask_no": 0.77},
                )()

        class _FakeSmartApeStrategy:
            def __init__(self) -> None:
                self.last_inputs: tuple[float, float] | None = None

            def infer_round_start(self, _market: Any) -> datetime:
                return datetime.now(timezone.utc)

            def get_position(self, _market: Any) -> Any:
                return None

            def evaluate(
                self,
                _market: Any,
                yes_ask: float,
                no_ask: float,
                *,
                round_start: datetime | None = None,
                existing: Any | None = None,
            ) -> StrategyDecision:
                _ = (round_start, existing)
                self.last_inputs = (yes_ask, no_ask)
                return StrategyDecision(
                    strategy="smart_ape",
                    direction="UP",
                    outcome="YES",
                    token_id=str(market.yes_token),
                    price=yes_ask,
                    amount_usdc=5.0,
                    score=70,
                    confidence=0.7,
                    priority=4,
                    reason="from_test",
                )

        realtime_feed = _FakeRealtimeFeed()
        smart_ape_strategy = _FakeSmartApeStrategy()
        selector = CandidateSelector(
            config=cfg,
            signal_engine_factory=lambda _symbol: None,  # type: ignore[return-value]
            realtime_feed=realtime_feed,  # type: ignore[arg-type]
            smart_ape_strategy=smart_ape_strategy,  # type: ignore[arg-type]
        )

        opp = asyncio.run(selector._check_strategies(market, 0.02))

        assert opp is not None
        assert realtime_feed.called is True
        assert smart_ape_strategy.last_inputs == (0.22, 0.77)
        assert opp.decision.price == 0.22
