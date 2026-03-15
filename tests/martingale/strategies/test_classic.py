from __future__ import annotations

import pytest

from src.martingale.strategies.classic import ClassicMartingale


@pytest.fixture
def strategy() -> ClassicMartingale:
    return ClassicMartingale()


def test_step0_base_stake(strategy: ClassicMartingale) -> None:
    r = strategy.compute(
        step=0,
        base_stake=10.0,
        bankroll=1000.0,
        won_last=False,
        session_state={},
        max_steps=5,
        max_exposure_pct=20.0,
    )
    assert r.stake == pytest.approx(10.0)
    assert r.next_step == 1
    assert r.capped is False


def test_step1_doubles(strategy: ClassicMartingale) -> None:
    r = strategy.compute(
        step=1,
        base_stake=10.0,
        bankroll=1000.0,
        won_last=False,
        session_state={},
        max_steps=5,
        max_exposure_pct=20.0,
    )
    assert r.stake == pytest.approx(20.0)
    assert r.next_step == 2


def test_win_resets_to_zero(strategy: ClassicMartingale) -> None:
    r = strategy.compute(
        step=3,
        base_stake=10.0,
        bankroll=1000.0,
        won_last=True,
        session_state={},
        max_steps=5,
        max_exposure_pct=20.0,
    )
    assert r.next_step == 0
    assert r.stake == pytest.approx(80.0)


def test_max_steps_cap_freezes_stake(strategy: ClassicMartingale) -> None:
    # step=5, max_steps=5 → effective_step = min(5, 4) = 4 → stake = 10 × 2^4 = 160 (not 320)
    r = strategy.compute(
        step=5,
        base_stake=10.0,
        bankroll=1000.0,
        won_last=False,
        session_state={},
        max_steps=5,
        max_exposure_pct=50.0,
    )
    assert r.capped is True
    assert r.cap_reason == "max_steps"
    assert r.next_step == 5
    assert r.stake == pytest.approx(160.0)  # frozen at max_steps-1 = step 4


def test_max_steps_cap_consistent_across_calls(strategy: ClassicMartingale) -> None:
    # Subsequent calls at frozen step produce the same stake
    r1 = strategy.compute(
        step=5, base_stake=10.0, bankroll=1000.0, won_last=False,
        session_state={}, max_steps=5, max_exposure_pct=50.0,
    )
    r2 = strategy.compute(
        step=5, base_stake=10.0, bankroll=1000.0, won_last=False,
        session_state={}, max_steps=5, max_exposure_pct=50.0,
    )
    assert r1.stake == r2.stake  # stake stays constant


def test_max_exposure_cap(strategy: ClassicMartingale) -> None:
    r = strategy.compute(
        step=4,
        base_stake=10.0,
        bankroll=500.0,
        won_last=False,
        session_state={},
        max_steps=10,
        max_exposure_pct=10.0,
    )
    assert r.stake == pytest.approx(50.0)
    assert r.capped is True
    assert r.cap_reason == "max_exposure"
