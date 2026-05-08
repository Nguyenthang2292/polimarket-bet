from __future__ import annotations

from src.btc_auto.adaptive_optimizer import (
    AdaptiveOptimizer,
    AdaptiveOptimizerConfig,
)


class TestAdaptiveOptimizer:
    def test_suggest_disabled(self) -> None:
        cfg = AdaptiveOptimizerConfig(enabled=False)
        opt = AdaptiveOptimizer(cfg)
        suggestions = opt.suggest(realized_vol=0.6, avg_spread=0.03, pair_accumulator_enabled=True)
        assert len(suggestions) == 0

    def test_suggest_pair_cost_high_vol(self) -> None:
        cfg = AdaptiveOptimizerConfig(enabled=True)
        opt = AdaptiveOptimizer(cfg)
        suggestions = opt.suggest(
            realized_vol=0.6,
            avg_spread=0.03,
            pair_accumulator_enabled=True,
        )
        assert len(suggestions) >= 1
        s = suggestions[0]
        assert s.param == "pair_accumulator.max_pair_cost"
        assert s.suggested < s.current

    def test_suggest_pair_cost_low_vol(self) -> None:
        cfg = AdaptiveOptimizerConfig(enabled=True)
        opt = AdaptiveOptimizer(cfg)
        suggestions = opt.suggest(
            realized_vol=0.1,
            avg_spread=0.003,
            pair_accumulator_enabled=True,
        )
        assert len(suggestions) >= 1
        s = suggestions[0]
        assert s.suggested > s.current

    def test_suggest_smart_ape_trending(self) -> None:
        cfg = AdaptiveOptimizerConfig(enabled=True)
        opt = AdaptiveOptimizer(cfg)
        suggestions = opt.suggest(
            btc_momentum_roc=0.01,
            smart_ape_enabled=True,
        )
        assert len(suggestions) >= 1
        s = suggestions[0]
        assert s.param == "smart_ape.window_minutes"
        assert s.suggested > s.current

    def test_suggest_smart_ape_choppy(self) -> None:
        cfg = AdaptiveOptimizerConfig(enabled=True)
        opt = AdaptiveOptimizer(cfg)
        suggestions = opt.suggest(
            btc_momentum_roc=0.0005,
            smart_ape_enabled=True,
        )
        assert len(suggestions) >= 1
        s = suggestions[0]
        assert s.suggested < s.current

    def test_apply_shadow_mode_does_not_change(self) -> None:
        cfg = AdaptiveOptimizerConfig(enabled=True, mode="shadow")
        opt = AdaptiveOptimizer(cfg)
        suggestions = opt.suggest(
            realized_vol=0.6,
            avg_spread=0.03,
            pair_accumulator_enabled=True,
        )
        applied = opt.apply(suggestions)
        assert applied == suggestions

    def test_apply_full_auto_respects_confidence(self) -> None:
        cfg = AdaptiveOptimizerConfig(enabled=True, mode="full_auto")
        opt = AdaptiveOptimizer(cfg)
        suggestions = opt.suggest(
            realized_vol=0.6,
            avg_spread=0.03,
            pair_accumulator_enabled=True,
        )
        applied = opt.apply(suggestions)
        assert len(applied) <= len(suggestions)

    def test_apply_full_auto_order_in_flight_skips(self) -> None:
        cfg = AdaptiveOptimizerConfig(enabled=True, mode="full_auto")
        opt = AdaptiveOptimizer(cfg)
        suggestions = opt.suggest(
            realized_vol=0.6,
            avg_spread=0.03,
            pair_accumulator_enabled=True,
        )
        applied = opt.apply(suggestions, is_order_in_flight=True)
        assert applied == []

    def test_suggest_uses_current_pair_cost_parameter(self) -> None:
        cfg = AdaptiveOptimizerConfig(enabled=True)
        opt = AdaptiveOptimizer(cfg)
        suggestions = opt.suggest(
            realized_vol=0.6,
            avg_spread=0.03,
            pair_accumulator_enabled=True,
            current_pair_cost=0.982,
        )
        assert suggestions
        assert suggestions[0].current == 0.982

    def test_suggest_uses_current_window_parameter(self) -> None:
        cfg = AdaptiveOptimizerConfig(enabled=True)
        opt = AdaptiveOptimizer(cfg)
        suggestions = opt.suggest(
            btc_momentum_roc=0.01,
            smart_ape_enabled=True,
            current_window_minutes=4,
        )
        assert suggestions
        assert suggestions[0].current == 4.0
