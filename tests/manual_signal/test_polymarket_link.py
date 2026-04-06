from __future__ import annotations

import pytest

from src.manual_signal.polymarket_link import PolymarketLinkResolver, is_supported_polymarket_link


def test_is_supported_polymarket_link_accepts_polymarket_domain_only() -> None:
    assert is_supported_polymarket_link(
        "https://polymarket.com/esports/dota-2/premier-series/dota2-l1ga-pi-2026-04-06"
    )
    assert is_supported_polymarket_link("https://polymarket.com/?market_id=1881444")
    assert not is_supported_polymarket_link("https://gamma-api.polymarket.com/markets/1881444")


def test_parse_reference_accepts_polymarket_market_id_query() -> None:
    parsed = PolymarketLinkResolver._parse_reference("https://polymarket.com/?market_id=1881444")

    assert parsed.kind == "market_id"
    assert parsed.value == "1881444"


def test_parse_reference_rejects_gamma_links() -> None:
    with pytest.raises(ValueError, match="khong ho tro gamma-api"):
        PolymarketLinkResolver._parse_reference("https://gamma-api.polymarket.com/markets/1881444")

