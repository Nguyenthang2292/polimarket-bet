from __future__ import annotations

from src.hermes_orchestrator.hard_limit_validator import HardLimitValidator


def _config() -> dict[str, object]:
    return {
        "btc_auto": {
            "enabled": True,
            "signal": {"score_threshold": 55, "poll_interval_sec": 30},
            "entry": {"poly_ratio_min": 48.0, "poly_ratio_max": 85.0},
            "sizing": {
                "fixed_amount_usdc": 1.0,
                "max_single_bet_usdc": 5.0,
                "low_balance_threshold_usdc": 20.0,
                "low_balance_fixed_usdc": 1.0,
            },
            "ml": {"enabled": False, "probability_threshold": 0.45},
            "smart_ape": {"enabled": False, "mode": "shadow", "max_position_usdc": 200.0},
            "pair_accumulator": {"enabled": False, "max_position_usdc": 200.0},
            "market_signal_layer": {
                "enabled": True,
                "mode": "shadow",
                "spot_poly_divergence": {"neutral_min": 0.35, "neutral_max": 0.65},
            },
            "resilience": {"enabled": False, "max_order_usdc": 5.0, "max_position_usdc": 200.0},
        }
    }


def test_btc_auto_validator_accepts_safe_patch() -> None:
    patch = {
        "btc_auto": {
            "signal": {"score_threshold": 60},
            "sizing": {"fixed_amount_usdc": 1.0, "max_single_bet_usdc": 1.0},
        }
    }

    result = HardLimitValidator(_config(), balance_usdc=10.0, target="btc_auto").validate(patch)

    assert result.valid
    assert result.requires_restart


def test_btc_auto_validator_rejects_non_whitelisted_fields() -> None:
    patch = {"btc_auto": {"dry_run": True}}

    result = HardLimitValidator(_config(), balance_usdc=100.0, target="btc_auto").validate(patch)

    assert not result.valid
    assert any("Forbidden field" in item for item in result.violations)


def test_btc_auto_validator_rejects_size_increase() -> None:
    patch = {"btc_auto": {"sizing": {"max_single_bet_usdc": 10.0}}}

    result = HardLimitValidator(_config(), balance_usdc=100.0, target="btc_auto").validate(patch)

    assert not result.valid
    assert any("max_single_bet_usdc" in item for item in result.violations)


def test_btc_auto_validator_forces_one_usdc_when_balance_low() -> None:
    patch = {"btc_auto": {"sizing": {"fixed_amount_usdc": 2.0}}}

    result = HardLimitValidator(_config(), balance_usdc=0.99, target="btc_auto").validate(patch)

    assert not result.valid
    assert any("balance=0.99 < $20" in item for item in result.violations)


def test_btc_auto_validator_accepts_strategy_patch() -> None:
    patch = {
        "btc_auto": {
            "smart_ape": {"enabled": True, "mode": "confirm", "max_position_usdc": 100.0},
            "market_signal_layer": {
                "mode": "confirm",
                "spot_poly_divergence": {"neutral_min": 0.30, "neutral_max": 0.70},
            },
            "adaptive_optimizer": {"enabled": True, "mode": "semi_auto", "max_param_change_pct": 5.0},
        }
    }

    result = HardLimitValidator(_config(), balance_usdc=100.0, target="btc_auto").validate(patch)

    assert result.valid
    assert result.requires_restart


def test_btc_auto_validator_rejects_strategy_position_increase() -> None:
    patch = {"btc_auto": {"smart_ape": {"max_position_usdc": 250.0}}}

    result = HardLimitValidator(_config(), balance_usdc=100.0, target="btc_auto").validate(patch)

    assert not result.valid
    assert any("smart_ape.max_position_usdc" in item for item in result.violations)


def test_btc_auto_validator_rejects_invalid_strategy_mode() -> None:
    patch = {"btc_auto": {"smart_ape": {"mode": "full_auto"}}}

    result = HardLimitValidator(_config(), balance_usdc=100.0, target="btc_auto").validate(patch)

    assert not result.valid
    assert any("smart_ape.mode" in item for item in result.violations)
