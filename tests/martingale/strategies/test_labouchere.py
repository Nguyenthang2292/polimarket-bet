from __future__ import annotations

import pytest

from src.martingale.strategies.labouchere import Labouchere


@pytest.fixture
def s() -> Labouchere:
    return Labouchere()


def test_initial_stake_is_first_plus_last(s: Labouchere) -> None:
    state: dict = {"sequence": [10.0, 15.0, 20.0]}
    r = s.compute(
        step=0,
        base_stake=10.0,
        bankroll=1000.0,
        won_last=False,
        session_state=state,
        max_steps=10,
        max_exposure_pct=50.0,
    )
    assert r.stake == pytest.approx(30.0)


def test_win_removes_ends(s: Labouchere) -> None:
    state: dict = {"sequence": [10.0, 15.0, 20.0]}
    s.compute(
        step=0,
        base_stake=10.0,
        bankroll=1000.0,
        won_last=True,
        session_state=state,
        max_steps=10,
        max_exposure_pct=50.0,
    )
    assert state["sequence"] == [15.0]


def test_loss_appends(s: Labouchere) -> None:
    state: dict = {"sequence": [10.0, 15.0, 20.0]}
    s.compute(
        step=0,
        base_stake=10.0,
        bankroll=1000.0,
        won_last=False,
        session_state=state,
        max_steps=10,
        max_exposure_pct=50.0,
    )
    assert state["sequence"][-1] == pytest.approx(30.0)


def test_empty_sequence_returns_base(s: Labouchere) -> None:
    state: dict = {"sequence": []}
    r = s.compute(
        step=0,
        base_stake=10.0,
        bankroll=1000.0,
        won_last=True,
        session_state=state,
        max_steps=10,
        max_exposure_pct=50.0,
    )
    assert r.stake == pytest.approx(10.0)
    assert r.next_step == 0
