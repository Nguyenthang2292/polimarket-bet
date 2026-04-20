from __future__ import annotations

from src.btc_auto.wallet_copy.models import WalletCopyConfig, apply_aggressive_preset


def _base_config() -> WalletCopyConfig:
    return WalletCopyConfig.from_mapping(
        {
            "enabled": True,
            "mode": "balanced",
            "scanner": {
                "top_wallet_limit": 500,
                "track_top_n": 10,
                "rescan_interval_hours": 12,
                "min_score_to_track": 70,
            },
            "monitor": {
                "poll_interval_sec": 30,
                "min_source_position_usdc": 500,
            },
            "signal": {
                "min_liquidity_usdc": 5000,
                "min_hours_to_resolution": 4,
                "max_price_drift_pct": 5,
                "dedup_window_minutes": 60,
            },
            "sizing": {
                "base_copy_ratio": 0.05,
                "max_copy_ratio": 0.15,
                "max_single_bet_usdc": 30,
                "min_bet_usdc": 1,
            },
            "exit": {
                "take_profit_pct": 130,
                "stop_loss_pct": 40,
                "unresolved_grace_sec": 3600,
            },
        }
    )


def test_apply_aggressive_preset_overrides_expected_gate_values() -> None:
    base = _base_config()
    aggressive = apply_aggressive_preset(base)

    assert aggressive.mode == "aggressive"
    assert aggressive.scanner.min_score_to_track == 55.0
    assert aggressive.monitor.min_source_position_usdc == 200.0
    assert aggressive.signal.min_liquidity_usdc == 2000.0
    assert aggressive.signal.min_hours_to_resolution == 2.0
    assert aggressive.signal.max_price_drift_pct == 10.0
    assert aggressive.signal.dedup_window_minutes == 30
    assert aggressive.scanner.track_top_n == 100


def test_apply_aggressive_preset_preserves_sizing_exit_and_dune_settings() -> None:
    base = _base_config()
    aggressive = apply_aggressive_preset(base)

    assert aggressive.sizing == base.sizing
    assert aggressive.exit == base.exit
    assert aggressive.scanner.top_wallet_limit == base.scanner.top_wallet_limit
    assert aggressive.scanner.rescan_interval_hours == base.scanner.rescan_interval_hours

