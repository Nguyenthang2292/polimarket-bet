from __future__ import annotations

import pytest

from src.martingale.strategies.oscars_grind import OscarsGrind


@pytest.fixture
def s() -> OscarsGrind:
    return OscarsGrind()


def test_loss_keeps_step(s: OscarsGrind) -> None:
    r = s.compute(
        step=2,
        base_stake=10.0,
        bankroll=1000.0,
        won_last=False,
        session_state={"session_profit": -20.0, "target_profit": 10.0},
        max_steps=10,
        max_exposure_pct=50.0,
    )
    assert r.next_step == 2


def test_win_advances_step(s: OscarsGrind) -> None:
    # deficit = 10 - (-100) = 110. next_stake at step 1 = 20 <= 110 → safe to advance
    r = s.compute(
        step=0,
        base_stake=10.0,
        bankroll=1000.0,
        won_last=True,
        session_state={"session_profit": -100.0, "target_profit": 10.0},
        max_steps=10,
        max_exposure_pct=50.0,
    )
    assert r.next_step == 1


def test_profit_clamp_prevents_overshoot(s: OscarsGrind) -> None:
    # deficit = 10 - (-2) = 12. next_stake at step+1 = 10*(1+2) = 30 > 12 → don't advance
    r = s.compute(
        step=1,
        base_stake=10.0,
        bankroll=1000.0,
        won_last=True,
        session_state={"session_profit": -2.0, "target_profit": 10.0},
        max_steps=10,
        max_exposure_pct=50.0,
    )
    assert r.next_step == 1  # clamped: would overshoot target


def test_profit_clamp_allows_advance_when_safe(s: OscarsGrind) -> None:
    # deficit = 10 - (-25) = 35. next_stake at step+1 = 10*(1+2) = 30 <= 35 → advance
    r = s.compute(
        step=1,
        base_stake=10.0,
        bankroll=1000.0,
        won_last=True,
        session_state={"session_profit": -25.0, "target_profit": 10.0},
        max_steps=10,
        max_exposure_pct=50.0,
    )
    assert r.next_step == 2  # safe to advance
