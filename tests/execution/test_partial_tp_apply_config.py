from __future__ import annotations

from src.execution.position_take_profit.models import (
    DEFAULT_TP_TIERS,
    FixedTierConfig,
    TrailingTierConfig,
)
from src.execution.position_take_profit_service import PositionTakeProfitService


def _svc() -> PositionTakeProfitService:
    return PositionTakeProfitService(
        wallet_provider=None,
        close_executor=None,
        event_bus=None,
        enabled=False,
    )


# ── Bug #14: tp_tiers via kwargs should not be silently ignored ───────────────

def test_apply_config_kwargs_tp_tiers_activates_custom_tiers() -> None:
    svc = _svc()
    custom_tiers = [
        {"at_pct": 20, "close_pct": 40},
        {"trailing": {"pullback_pct": 8, "floor_pct": 35}},
    ]

    svc.apply_config(tp_tiers=custom_tiers)

    assert svc._tiers_have_override() is True
    assert svc._parsed_tiers == [
        FixedTierConfig(at_pct=20.0, close_pct=40.0),
        TrailingTierConfig(pullback_pct=8.0, floor_pct=35.0),
    ]


def test_apply_config_payload_dict_tp_tiers_activates_custom_tiers() -> None:
    svc = _svc()
    payload = {
        "tp_tiers": [
            {"at_pct": 25, "close_pct": 50},
            {"trailing": {"pullback_pct": 12, "floor_pct": 45}},
        ]
    }

    svc.apply_config(payload)

    assert svc._parsed_tiers == [
        FixedTierConfig(at_pct=25.0, close_pct=50.0),
        TrailingTierConfig(pullback_pct=12.0, floor_pct=45.0),
    ]


def test_apply_config_combined_payload_and_kwargs_merges_correctly() -> None:
    svc = _svc()
    svc.apply_config({"target_pct": 20.0}, tp_tiers=[
        {"at_pct": 15, "close_pct": 30},
        {"trailing": {"pullback_pct": 10, "floor_pct": 40}},
    ])

    assert svc._target_pct == 20.0
    assert svc._parsed_tiers[0] == FixedTierConfig(at_pct=15.0, close_pct=30.0)


# ── Bug #18: invalid tiers revert to defaults, not broken state ───────────────

def test_apply_config_invalid_tiers_reverts_to_defaults() -> None:
    svc = _svc()
    # First set valid custom tiers
    svc.apply_config(tp_tiers=[
        {"at_pct": 20, "close_pct": 40},
        {"trailing": {"pullback_pct": 8, "floor_pct": 35}},
    ])
    assert svc._parsed_tiers[0] == FixedTierConfig(at_pct=20.0, close_pct=40.0)

    # Now send invalid tiers — should revert to DEFAULT_TP_TIERS, not keep custom
    svc.apply_config(tp_tiers=[])  # invalid: empty list

    assert svc._parsed_tiers == list(DEFAULT_TP_TIERS)
    assert svc._tiers_have_override() is True  # still active


def test_apply_config_invalid_tiers_keeps_tiers_active() -> None:
    svc = _svc()
    svc.apply_config(tp_tiers=[{"at_pct": 10, "close_pct": -5}, {"trailing": {"pullback_pct": 10, "floor_pct": 40}}])

    assert svc._tiers_have_override() is True
    assert svc._parsed_tiers == list(DEFAULT_TP_TIERS)


# ── Tiers always active (Bug #3 guarantee) ────────────────────────────────────

def test_tiers_active_immediately_on_init_using_defaults() -> None:
    svc = _svc()

    assert svc._tiers_have_override() is True
    assert svc._parsed_tiers == list(DEFAULT_TP_TIERS)


def test_apply_config_without_tp_tiers_leaves_existing_tiers_unchanged() -> None:
    svc = _svc()
    svc.apply_config(tp_tiers=[
        {"at_pct": 20, "close_pct": 40},
        {"trailing": {"pullback_pct": 8, "floor_pct": 35}},
    ])
    expected = list(svc._parsed_tiers)

    svc.apply_config(target_pct=25.0)  # no tp_tiers

    assert svc._parsed_tiers == expected
