from __future__ import annotations

from datetime import timedelta

from src.btc_auto.wallet_copy.models import WalletProfile, utc_now
from src.btc_auto.wallet_copy.scorer import WalletPerformanceScorer, check_disqualified, score_wallet


def _profile(**overrides):
    base = WalletProfile(
        address="0xabc",
        win_rate=0.7,
        roi_90d=0.8,
        roi_30d=0.6,
        roi_7d=0.5,
        total_trades=40,
        sharpe_ratio=1.8,
        market_diversity=12,
        first_seen_at=utc_now() - timedelta(days=90),
        last_active_at=utc_now() - timedelta(days=1),
    )
    for key, value in overrides.items():
        setattr(base, key, value)
    return base


# --- score_wallet ---

def test_score_wallet_happy_path() -> None:
    value = score_wallet(_profile())
    assert value > 50.0


def test_score_wallet_caps_roi_sharpe_and_diversity() -> None:
    high = _profile(roi_90d=9.0, sharpe_ratio=10.0, market_diversity=500)
    value = score_wallet(high)
    assert value <= 100.0


def test_roi_score_uses_combined_weights() -> None:
    base_score = score_wallet(_profile())
    low_roi_score = score_wallet(_profile(roi_7d=0.0, roi_30d=0.0))
    assert base_score > low_roi_score


# --- disqualify: history_too_short (threshold: 30) ---

def test_disqualify_history_too_short() -> None:
    disq, reason = check_disqualified(_profile(total_trades=10))
    assert disq is True
    assert reason == "history_too_short"


def test_disqualify_history_too_short_boundary() -> None:
    # 25 trades: old threshold (20) would pass, new threshold (30) disqualifies
    disq, reason = check_disqualified(_profile(total_trades=25))
    assert disq is True
    assert reason == "history_too_short"


def test_not_disqualify_history_at_threshold() -> None:
    disq, _ = check_disqualified(_profile(total_trades=30))
    assert disq is False


# --- disqualify: inactive_30d ---

def test_disqualify_inactive_30d() -> None:
    disq, reason = check_disqualified(_profile(last_active_at=utc_now() - timedelta(days=31)))
    assert disq is True
    assert reason == "inactive_30d"


# --- disqualify: single_market (threshold: 5) ---

def test_disqualify_market_diversity() -> None:
    disq, reason = check_disqualified(_profile(market_diversity=2))
    assert disq is True
    assert reason == "single_market"


def test_disqualify_market_diversity_boundary() -> None:
    # market_diversity=4: old threshold (3) would pass, new threshold (5) disqualifies
    disq, reason = check_disqualified(_profile(market_diversity=4))
    assert disq is True
    assert reason == "single_market"


def test_not_disqualify_market_diversity_at_threshold() -> None:
    disq, _ = check_disqualified(_profile(market_diversity=5))
    assert disq is False


# --- disqualify: win_rate_too_low ---

def test_disqualify_win_rate_low() -> None:
    disq, reason = check_disqualified(_profile(win_rate=0.54))
    assert disq is True
    assert reason == "win_rate_too_low"


# --- disqualify: roi_negative_7d (Option C — short-term override) ---

def test_disqualify_roi_negative_7d() -> None:
    disq, reason = check_disqualified(_profile(roi_7d=-0.01))
    assert disq is True
    assert reason == "roi_negative_7d"


def test_disqualify_roi_negative_7d_regardless_of_other_rois() -> None:
    # roi_7d negative always disqualifies even if 30d/90d are positive
    disq, reason = check_disqualified(_profile(roi_7d=-0.5, roi_30d=1.0, roi_90d=1.0))
    assert disq is True
    assert reason == "roi_negative_7d"


# --- disqualify: roi_negative_medium (roi_30d < 0 AND roi_90d < 0) ---

def test_disqualify_roi_negative_medium_both_negative() -> None:
    disq, reason = check_disqualified(_profile(roi_7d=0.1, roi_30d=-0.1, roi_90d=-0.1))
    assert disq is True
    assert reason == "roi_negative_medium"


def test_not_disqualify_roi_30d_negative_only() -> None:
    # roi_30d negative alone (roi_90d positive) — AND condition not met
    disq, _ = check_disqualified(_profile(roi_7d=0.3, roi_30d=-0.1, roi_90d=0.5))
    assert disq is False


def test_not_disqualify_roi_90d_negative_only() -> None:
    # roi_90d negative alone (roi_30d positive) — AND condition not met
    disq, _ = check_disqualified(_profile(roi_7d=0.3, roi_30d=0.5, roi_90d=-0.1))
    assert disq is False


def test_not_disqualify_wallet_recovering() -> None:
    # roi_90d negative but roi_30d and roi_7d positive = recovery in progress, not disqualified
    disq, _ = check_disqualified(_profile(roi_90d=-0.2, roi_30d=0.3, roi_7d=0.4))
    assert disq is False


# --- disqualify: roi_30d_severe (roi_30d < -50%) ---

def test_disqualify_roi_30d_severe() -> None:
    # roi_30d=-71% (like screenshot) — disqualified even if roi_90d is positive
    disq, reason = check_disqualified(_profile(roi_7d=0.1, roi_30d=-0.71, roi_90d=0.5))
    assert disq is True
    assert reason == "roi_30d_severe"


def test_disqualify_roi_30d_severe_at_threshold() -> None:
    # exactly -50.1% triggers the rule
    disq, reason = check_disqualified(_profile(roi_7d=0.1, roi_30d=-0.501, roi_90d=0.5))
    assert disq is True
    assert reason == "roi_30d_severe"


def test_not_disqualify_roi_30d_moderate_negative() -> None:
    # roi_30d=-30% with positive roi_90d — below severe threshold, no disqualify
    disq, _ = check_disqualified(_profile(roi_7d=0.1, roi_30d=-0.30, roi_90d=0.5))
    assert disq is False


def test_disqualify_roi_30d_severe_exact_boundary() -> None:
    # roi_30d=-50% exactly should NOT trigger (strict <)
    disq, _ = check_disqualified(_profile(roi_7d=0.1, roi_30d=-0.50, roi_90d=0.5))
    assert disq is False


# --- rank_and_select ---

def test_rank_and_select_tracked_wallets() -> None:
    scorer = WalletPerformanceScorer()
    profiles = [
        _profile(address="0x1", win_rate=0.8),
        _profile(address="0x2", win_rate=0.75),
        _profile(address="0x3", win_rate=0.7),
    ]

    ranked = scorer.rank_and_select(
        profiles,
        min_score_to_track=0.0,
        track_top_n=2,
    )

    tracked = [profile.address for profile in ranked if profile.is_tracked == "TRUE"]
    assert len(tracked) == 2
