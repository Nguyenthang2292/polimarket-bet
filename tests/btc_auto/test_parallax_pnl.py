from __future__ import annotations

from datetime import datetime, timedelta, timezone

from src.btc_auto.parallax_models import ParallaxPnLEvent, ParallaxRollingPnL


def test_rolling_pnl_tracks_loss_and_purges_old_events() -> None:
    pnl = ParallaxRollingPnL(window_seconds=60)
    now = datetime.now(timezone.utc)

    pnl.record_event(
        ParallaxPnLEvent(
            market_id="mkt_1",
            condition_id="cond_1",
            strategy="copy_trade",
            event_type="buy",
            amount_usdc=1.0,
            realized_pnl_usdc=0.50,
            timestamp=now,
        )
    )
    pnl.record_event(
        ParallaxPnLEvent(
            market_id="mkt_1",
            condition_id="cond_1",
            strategy="copy_trade",
            event_type="fee",
            amount_usdc=1.0,
            realized_pnl_usdc=-0.25,
            timestamp=now - timedelta(seconds=120),
        )
    )

    assert pnl.realized_profit_usdc == 0.50
    assert pnl.realized_loss_usdc == 0.0
    assert pnl.realized_pnl_usdc() == 0.50
