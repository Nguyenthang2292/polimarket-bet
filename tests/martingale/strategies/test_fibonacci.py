from __future__ import annotations

import pytest

from src.martingale.strategies.fibonacci import FibonacciMartingale


@pytest.fixture
def s() -> FibonacciMartingale:
    return FibonacciMartingale()


def test_step0(s: FibonacciMartingale) -> None:
    r = s.compute(
        step=0,
        base_stake=10.0,
        bankroll=1000.0,
        won_last=False,
        session_state={},
        max_steps=10,
        max_exposure_pct=50.0,
    )
    assert r.stake == pytest.approx(10.0)


def test_step4(s: FibonacciMartingale) -> None:
    r = s.compute(
        step=4,
        base_stake=10.0,
        bankroll=1000.0,
        won_last=False,
        session_state={},
        max_steps=10,
        max_exposure_pct=50.0,
    )
    assert r.stake == pytest.approx(50.0)


def test_win_retreats_two(s: FibonacciMartingale) -> None:
    r = s.compute(
        step=5,
        base_stake=10.0,
        bankroll=1000.0,
        won_last=True,
        session_state={},
        max_steps=10,
        max_exposure_pct=50.0,
    )
    assert r.next_step == 3
