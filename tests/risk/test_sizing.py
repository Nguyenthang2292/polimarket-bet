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
