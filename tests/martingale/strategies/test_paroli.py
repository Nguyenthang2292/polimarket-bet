from __future__ import annotations

import pytest

from src.martingale.strategies.paroli import Paroli


@pytest.fixture
def s() -> Paroli:
    return Paroli()


def test_loss_resets(s: Paroli) -> None:
    r = s.compute(
        step=2,
        base_stake=10.0,
        bankroll=1000.0,
        won_last=False,
        session_state={},
        max_steps=5,
        max_exposure_pct=50.0,
    )
    assert r.next_step == 0


def test_win_advances(s: Paroli) -> None:
    r = s.compute(
        step=1,
        base_stake=10.0,
        bankroll=1000.0,
        won_last=True,
        session_state={},
        max_steps=5,
        max_exposure_pct=50.0,
    )
    assert r.next_step == 2


def test_third_win_resets(s: Paroli) -> None:
    r = s.compute(
        step=3,
        base_stake=10.0,
        bankroll=1000.0,
        won_last=True,
        session_state={},
        max_steps=5,
        max_exposure_pct=50.0,
    )
    assert r.next_step == 0
