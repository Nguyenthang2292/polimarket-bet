import pytest

from src.risk.sizing import PositionSizer


def test_percent_mode_basic() -> None:
    sizer = PositionSizer()
    stake = sizer.compute_percent(
        bankroll=10_000.0,
        stake_pct=3.0,
        min_stake=5.0,
        max_stake=500.0,
    )
    assert stake == pytest.approx(300.0)


def test_percent_mode_clamped_to_max() -> None:
    sizer = PositionSizer()
    stake = sizer.compute_percent(
        bankroll=100_000.0,
        stake_pct=3.0,
        min_stake=5.0,
        max_stake=200.0,
    )
    assert stake == 200.0


def test_kelly_mode_basic() -> None:
    sizer = PositionSizer()
    stake = sizer.compute_kelly(
        bankroll=10_000.0,
        win_prob=0.65,
        odds=2.0,
        kelly_fraction=0.5,
        kelly_cap_pct=5.0,
    )
    assert stake > 0
    assert stake <= 10_000.0 * 0.05


def test_kelly_mode_negative_edge_returns_zero() -> None:
    sizer = PositionSizer()
    stake = sizer.compute_kelly(
        bankroll=10_000.0,
        win_prob=0.30,
        odds=1.5,
        kelly_fraction=0.5,
        kelly_cap_pct=5.0,
    )
    assert stake == 0.0


def test_side_aware_kelly_yes_basic() -> None:
    sizer = PositionSizer()
    result = sizer.compute_side_aware_kelly(
        bankroll=10_000.0,
        side="YES",
        token_price=0.40,
        win_prob=0.55,
        kelly_fraction=0.5,
        profile_cap_pct=10.0,
        hard_cap_pct=15.0,
    )
    assert result.fallback_used is False
    assert result.stake == pytest.approx(1000.0)
    assert result.capped is True
    assert result.effective_cap_pct == pytest.approx(10.0)


def test_side_aware_kelly_no_basic() -> None:
    sizer = PositionSizer()
    result = sizer.compute_side_aware_kelly(
        bankroll=10_000.0,
        side="NO",
        token_price=0.20,
        win_prob=0.70,
        kelly_fraction=0.5,
        profile_cap_pct=10.0,
        hard_cap_pct=15.0,
    )
    assert result.fallback_used is False
    assert result.stake == pytest.approx(1000.0)
    assert result.effective_cap_pct == pytest.approx(10.0)


def test_side_aware_kelly_uses_min_cap_and_marks_capped() -> None:
    sizer = PositionSizer()
    result = sizer.compute_side_aware_kelly(
        bankroll=10_000.0,
        side="YES",
        token_price=0.30,
        win_prob=0.70,
        kelly_fraction=0.5,
        profile_cap_pct=30.0,
        hard_cap_pct=15.0,
    )
    assert result.fallback_used is False
    assert result.effective_cap_pct == pytest.approx(15.0)
    assert result.capped is True
    assert result.stake == pytest.approx(1500.0)


def test_side_aware_kelly_non_positive_full_kelly_fallback() -> None:
    sizer = PositionSizer()
    result = sizer.compute_side_aware_kelly(
        bankroll=10_000.0,
        side="YES",
        token_price=0.40,
        win_prob=0.30,
        kelly_fraction=0.5,
        profile_cap_pct=10.0,
        hard_cap_pct=15.0,
    )
    assert result.fallback_used is True
    assert result.stake == 0.0
    assert result.fallback_reason == "non_positive_full_kelly"


def test_side_aware_kelly_win_prob_zero_fallback() -> None:
    sizer = PositionSizer()
    result = sizer.compute_side_aware_kelly(
        bankroll=10_000.0,
        side="YES",
        token_price=0.40,
        win_prob=0.0,
        kelly_fraction=0.5,
        profile_cap_pct=10.0,
        hard_cap_pct=15.0,
    )
    assert result.fallback_used is True
    assert result.stake == 0.0
    assert result.fallback_reason == "non_positive_full_kelly"
