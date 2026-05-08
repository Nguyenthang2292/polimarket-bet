from __future__ import annotations

from datetime import datetime, timezone

from src.btc_auto.market_finder import Market


def make_market(
    *,
    market_id: str = "mkt_test_1",
    question: str = "Bitcoin up or down in 15 min?",
    yes_price: float = 0.48,
    no_price: float = 0.49,
    yes_token: str = "tok_yes_001",
    no_token: str = "tok_no_001",
    liquidity: float = 1000.0,
    closes_at: datetime | None = None,
    asset_code: str = "BTC",
    ccxt_symbol: str = "BTC/USDT",
    condition_id: str = "cond_001",
) -> Market:
    return Market(
        market_id=market_id,
        question=question,
        yes_price=yes_price,
        no_price=no_price,
        yes_ratio_pct=50.0,
        liquidity=liquidity,
        closes_at=closes_at or datetime(2026, 12, 31, tzinfo=timezone.utc),
        yes_token=yes_token,
        no_token=no_token,
        asset_code=asset_code,
        ccxt_symbol=ccxt_symbol,
        condition_id=condition_id,
    )
