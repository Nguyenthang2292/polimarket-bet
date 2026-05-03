from __future__ import annotations

import math
from typing import Any

import pytest

from src.execution.position_take_profit.models import FixedTierConfig, TokenRuntime, TrailingTierConfig
from src.execution.position_take_profit.tiers_mixin import PartialTpTiersMixin


class _TierHarness(PartialTpTiersMixin):
    def __init__(self) -> None:
        self._token_runtime: dict[str, TokenRuntime] = {}
        self.__init_tiers__()


def _assert_close(actual: object, expected: float, *, tol: float = 1e-9) -> None:
    assert isinstance(actual, (int, float))
    assert math.isclose(float(actual), expected, rel_tol=tol, abs_tol=tol)


def test_tiers_are_active_by_default_using_default_tiers() -> None:
    harness = _TierHarness()

    assert harness._tiers_have_override() is True
    assert len(harness._parsed_tiers) == 3


def test_load_tiers_from_payload_parses_valid_fixed_and_trailing_tiers() -> None:
    harness = _TierHarness()

    tiers = harness._load_tiers_from_payload(
        {
            "tp_tiers": [
                {"at_pct": 12, "close_pct": 25},
                {"at_pct": 25, "close_pct": 50},
                {"trailing": {"pullback_pct": 8, "floor_pct": 35}},
            ]
        }
    )

    assert tiers == [
        FixedTierConfig(at_pct=12.0, close_pct=25.0),
        FixedTierConfig(at_pct=25.0, close_pct=50.0),
        TrailingTierConfig(pullback_pct=8.0, floor_pct=35.0),
    ]


@pytest.mark.parametrize(
    "payload",
    [
        {"tp_tiers": []},
        {"tp_tiers": [{"trailing": {"pullback_pct": 10, "floor_pct": 40}}]},
        {
            "tp_tiers": [
                {"at_pct": 20, "close_pct": 30},
                {"at_pct": 15, "close_pct": 30},
                {"trailing": {"pullback_pct": 10, "floor_pct": 40}},
            ]
        },
        {
            "tp_tiers": [
                {"at_pct": 15, "close_pct": 70},
                {"at_pct": 30, "close_pct": 40},
                {"trailing": {"pullback_pct": 10, "floor_pct": 40}},
            ]
        },
        {
            "tp_tiers": [
                {"at_pct": 15, "close_pct": 30},
                {"trailing": {"pullback_pct": 0, "floor_pct": 40}},
            ]
        },
    ],
)
def test_load_tiers_from_payload_rejects_invalid_configs(payload: dict[str, Any]) -> None:
    harness = _TierHarness()

    with pytest.raises(ValueError):
        harness._load_tiers_from_payload(payload)


def test_fixed_tier_triggers_at_boundary_using_original_qty() -> None:
    harness = _TierHarness()
    harness._parsed_tiers = [FixedTierConfig(at_pct=15.0, close_pct=30.0)]
    harness._tiers_active = True
    harness._token_runtime["token-1"] = TokenRuntime(token_id="token-1", original_qty=10.0)

    assert harness._get_close_qty("token-1", 14.999, 10.0) is None
    _assert_close(harness._get_close_qty("token-1", 15.0, 10.0), 3.0)


def test_trailing_tier_tracks_peak_and_respects_floor_protection() -> None:
    harness = _TierHarness()
    harness._parsed_tiers = [TrailingTierConfig(pullback_pct=10.0, floor_pct=40.0)]
    harness._tiers_active = True
    runtime = TokenRuntime(token_id="token-1", original_qty=10.0)
    harness._token_runtime["token-1"] = runtime

    assert harness._get_close_qty("token-1", 55.0, 2.0) is None
    _assert_close(runtime.peak_pnl_pct, 55.0)
    assert runtime.trailing_active is True

    assert harness._get_close_qty("token-1", 39.0, 2.0) is None
    _assert_close(runtime.peak_pnl_pct, 55.0)

    _assert_close(harness._get_close_qty("token-1", 45.0, 2.0), 2.0)


# ── Bug #8: close_pct <= 0 validation ────────────────────────────────────────

def test_validate_tiers_rejects_zero_close_pct() -> None:
    harness = _TierHarness()
    with pytest.raises(ValueError, match="close_pct must be > 0"):
        harness._load_tiers_from_payload(
            {
                "tp_tiers": [
                    {"at_pct": 15, "close_pct": 0},
                    {"trailing": {"pullback_pct": 10, "floor_pct": 40}},
                ]
            }
        )


def test_validate_tiers_rejects_negative_close_pct() -> None:
    harness = _TierHarness()
    with pytest.raises(ValueError, match="close_pct must be > 0"):
        harness._load_tiers_from_payload(
            {
                "tp_tiers": [
                    {"at_pct": 15, "close_pct": -5},
                    {"trailing": {"pullback_pct": 10, "floor_pct": 40}},
                ]
            }
        )


# ── Bug #5: peak not mutated during IN_FLIGHT ─────────────────────────────────

def test_trailing_peak_not_advanced_during_in_flight() -> None:
    harness = _TierHarness()
    harness._parsed_tiers = [TrailingTierConfig(pullback_pct=10.0, floor_pct=40.0)]
    harness._tiers_active = True
    runtime = TokenRuntime(token_id="t", original_qty=5.0, state="IDLE")
    harness._token_runtime["t"] = runtime

    harness._get_close_qty("t", 60.0, 5.0)
    assert runtime.peak_pnl_pct == 60.0

    runtime.state = "IN_FLIGHT"
    harness._get_close_qty("t", 70.0, 5.0)
    assert runtime.peak_pnl_pct == 60.0, "peak must not advance while IN_FLIGHT"


def test_trailing_peak_not_advanced_during_retry_pending() -> None:
    harness = _TierHarness()
    harness._parsed_tiers = [TrailingTierConfig(pullback_pct=10.0, floor_pct=40.0)]
    harness._tiers_active = True
    runtime = TokenRuntime(token_id="t", original_qty=5.0, state="IDLE", peak_pnl_pct=50.0)
    harness._token_runtime["t"] = runtime

    runtime.state = "RETRY_PENDING"
    harness._get_close_qty("t", 80.0, 5.0)
    assert runtime.peak_pnl_pct == 50.0, "peak must not advance while RETRY_PENDING"


def test_trailing_peak_advances_when_idle() -> None:
    harness = _TierHarness()
    harness._parsed_tiers = [TrailingTierConfig(pullback_pct=10.0, floor_pct=40.0)]
    harness._tiers_active = True
    runtime = TokenRuntime(token_id="t", original_qty=5.0, state="IDLE")
    harness._token_runtime["t"] = runtime

    harness._get_close_qty("t", 45.0, 5.0)
    assert runtime.peak_pnl_pct == 45.0

    harness._get_close_qty("t", 60.0, 5.0)
    assert runtime.peak_pnl_pct == 60.0


# ── Bug #3: tiers always active ───────────────────────────────────────────────

def test_tiers_active_with_custom_parsed_tiers() -> None:
    harness = _TierHarness()
    harness._parsed_tiers = [
        FixedTierConfig(at_pct=20.0, close_pct=50.0),
        TrailingTierConfig(pullback_pct=8.0, floor_pct=30.0),
    ]
    harness._tiers_active = True
    assert harness._tiers_have_override() is True


def test_load_tiers_from_payload_returns_defaults_when_tp_tiers_is_none() -> None:
    harness = _TierHarness()
    tiers = harness._load_tiers_from_payload({"tp_tiers": None})
    assert len(tiers) == 3
