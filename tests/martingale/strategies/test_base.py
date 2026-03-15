from __future__ import annotations

from src.martingale.strategies.base import StepResult


def test_step_result_not_capped() -> None:
    r = StepResult(next_step=1, stake=20.0, capped=False, cap_reason=None)
    assert r.next_step == 1
    assert r.stake == 20.0
    assert r.capped is False
    assert r.cap_reason is None


def test_step_result_capped() -> None:
    r = StepResult(next_step=2, stake=50.0, capped=True, cap_reason="max_steps")
    assert r.capped is True
    assert r.cap_reason == "max_steps"
