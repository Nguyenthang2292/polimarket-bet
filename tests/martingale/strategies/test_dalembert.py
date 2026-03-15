from __future__ import annotations

import pytest

from src.martingale.strategies.dalembert import DAlembert


@pytest.fixture
def s() -> DAlembert:
    return DAlembert()


def test_linear_increase_on_loss(s: DAlembert) -> None:
    r = s.compute(
        step=2,
        base_stake=10.0,
        bankroll=1000.0,
        won_last=False,
        session_state={},
        max_steps=10,
        max_exposure_pct=50.0,
    )
    assert r.stake == pytest.approx(30.0)
    assert r.next_step == 3


def test_linear_decrease_on_win(s: DAlembert) -> None:
    r = s.compute(
        step=3,
        base_stake=10.0,
        bankroll=1000.0,
        won_last=True,
        session_state={},
        max_steps=10,
        max_exposure_pct=50.0,
    )
    assert r.next_step == 2


def test_floor_at_zero(s: DAlembert) -> None:
    r = s.compute(
        step=0,
        base_stake=10.0,
        bankroll=1000.0,
        won_last=True,
        session_state={},
        max_steps=10,
        max_exposure_pct=50.0,
    )
    assert r.next_step == 0
