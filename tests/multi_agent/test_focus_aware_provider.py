from __future__ import annotations

from src.ingestion.gamma_client import PolymarketGammaClient
from src.multi_agent.event_bus import EventBus
from src.multi_agent.focus_aware_provider import FocusAwareProvider
from src.multi_agent.providers.arbitrage_signal_provider import ArbitrageSignalProvider
from src.multi_agent.providers.copycat_signal_provider import CopycatSignalProvider
from src.multi_agent.providers.news_market_provider import NewsMarketProvider
from src.multi_agent.providers.sniper_signal_provider import SniperSignalProvider
from src.multi_agent.providers.whale_data_provider import WhaleDataProvider
from src.wallet_copy.repository import WalletCopyRepository
from typing import Any, cast


class _NoopWalletRepo:
    def list_all_wallet_profiles(self) -> list[Any]:
        return []

    def get_recent_trades_for_wallet(self, wallet_address: str, *, within_minutes: int) -> list[Any]:
        _ = (wallet_address, within_minutes)
        return []


def test_providers_are_focus_aware_protocol_instances() -> None:
    gamma = PolymarketGammaClient()
    bus = EventBus()
    news = NewsMarketProvider(gamma_client=gamma)
    sniper = SniperSignalProvider(gamma_client=gamma)
    arbitrage = ArbitrageSignalProvider(gamma_client=gamma)
    copycat = CopycatSignalProvider(event_bus=bus)
    whale = WhaleDataProvider(
        repository=cast(WalletCopyRepository, _NoopWalletRepo()),
        gamma_client=gamma,
    )

    assert isinstance(news, FocusAwareProvider)
    assert isinstance(sniper, FocusAwareProvider)
    assert isinstance(whale, FocusAwareProvider)
    assert isinstance(arbitrage, FocusAwareProvider)
    assert isinstance(copycat, FocusAwareProvider)
