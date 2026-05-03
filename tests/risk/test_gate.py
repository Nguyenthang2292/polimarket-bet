from src.db.models import RiskProfileConfig
from src.risk.gate import RiskGate


AGGRESSIVE_PROFILE = RiskProfileConfig(
    name="aggressive",
    max_loss_day_pct=10.0,
    max_stake_trade_pct=30.0,
    max_open_positions=15,
    kelly_fraction=0.75,
    kelly_cap_pct=10.0,
)


def test_gate_passes_when_within_limits() -> None:
    gate = RiskGate()
    result = gate.evaluate(
        profile=AGGRESSIVE_PROFILE,
        current_open_positions=5,
        daily_loss_pct=2.0,
        spread=0.02,
        liquidity=50_000,
    )
    assert result.approved is True


def test_gate_rejects_when_max_positions_reached() -> None:
    gate = RiskGate()
    result = gate.evaluate(
        profile=AGGRESSIVE_PROFILE,
        current_open_positions=15,
        daily_loss_pct=2.0,
        spread=0.02,
        liquidity=50_000,
    )
    assert result.approved is False
    assert "max_open_positions" in result.rejection_reason


def test_gate_rejects_when_daily_loss_exceeded() -> None:
    gate = RiskGate()
    result = gate.evaluate(
        profile=AGGRESSIVE_PROFILE,
        current_open_positions=3,
        daily_loss_pct=11.0,
        spread=0.02,
        liquidity=50_000,
    )
    assert result.approved is False
    assert "daily_loss" in result.rejection_reason


def test_gate_rejects_high_spread() -> None:
    gate = RiskGate(max_spread=0.05)
    result = gate.evaluate(
        profile=AGGRESSIVE_PROFILE,
        current_open_positions=3,
        daily_loss_pct=2.0,
        spread=0.10,
        liquidity=50_000,
    )
    assert result.approved is False
    assert "spread" in result.rejection_reason
