from __future__ import annotations

from datetime import timedelta

from src.btc_auto.wallet_copy.models import WalletProfile, utc_now
from src.btc_auto.wallet_copy.scorer import WalletPerformanceScorer, check_disqualified, score_wallet


def _profile(**overrides):
    base = WalletProfile(
        address="0xabc",
        win_rate=0.7,
        roi_90d=0.8,
        total_trades=40,
        sharpe_ratio=1.8,
        market_diversity=12,
        first_seen_at=utc_now() - timedelta(days=90),
        last_active_at=utc_now() - timedelta(days=1),
    )
    for key, value in overrides.items():
        setattr(base, key, value)
    return base


def test_score_wallet_happy_path() -> None:
    value = score_wallet(_profile())
    assert value > 50.0


def test_score_wallet_caps_roi_sharpe_and_diversity() -> None:
    high = _profile(roi_90d=9.0, sharpe_ratio=10.0, market_diversity=500)
    value = score_wallet(high)
    assert value <= 100.0


def test_disqualify_history_too_short() -> None:
    disq, reason = check_disqualified(_profile(total_trades=10))
    assert disq is True
    assert reason == "history_too_short"


def test_disqualify_inactive_30d() -> None:
    disq, reason = check_disqualified(_profile(last_active_at=utc_now() - timedelta(days=31)))
    assert disq is True
    assert reason == "inactive_30d"


def test_disqualify_market_diversity() -> None:
    disq, reason = check_disqualified(_profile(market_diversity=2))
    assert disq is True
    assert reason == "single_market"


def test_disqualify_win_rate_low() -> None:
    disq, reason = check_disqualified(_profile(win_rate=0.54))
    assert disq is True
    assert reason == "win_rate_too_low"


def test_disqualify_roi_negative() -> None:
    disq, reason = check_disqualified(_profile(roi_90d=-0.01))
    assert disq is True
    assert reason == "roi_negative"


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

