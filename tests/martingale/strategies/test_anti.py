from __future__ import annotations

import pytest

from src.martingale.strategies.anti import AntiMartingale


@pytest.fixture
def s() -> AntiMartingale:
    return AntiMartingale()


def test_loss_resets(s: AntiMartingale) -> None:
    r = s.compute(
        step=3,
        base_stake=10.0,
        bankroll=1000.0,
        won_last=False,
        session_state={},
        max_steps=5,
        max_exposure_pct=20.0,
    )
    assert r.next_step == 0


def test_win_advances(s: AntiMartingale) -> None:
    r = s.compute(
        step=1,
        base_stake=10.0,
        bankroll=1000.0,
        won_last=True,
        session_state={},
        max_steps=5,
        max_exposure_pct=20.0,
    )
    assert r.next_step == 2
    assert r.stake == pytest.approx(20.0)
