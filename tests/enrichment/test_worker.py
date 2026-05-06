from __future__ import annotations

from datetime import datetime
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.config import settings
from src.enrichment.worker import run_enrichment_cycle
from src.events.schemas import MarketCandidateEvent


def _market_message(market_id: str) -> dict[str, str]:
    event = MarketCandidateEvent(
        market_id=market_id,
        condition_id=f"cond-{market_id}",
        token_yes=f"yes-{market_id}",
        token_no=f"no-{market_id}",
        sport="soccer",
        spread=0.01,
        liquidity=1000.0,
        volume=500.0,
        resolve_time=datetime(2026, 4, 1),
        implied_prob_yes=0.6,
    )
    return {
        "Body": event.model_dump_json(),
        "ReceiptHandle": f"rh-{market_id}",
    }


@pytest.mark.asyncio
async def test_run_enrichment_cycle_skips_when_signal_api_lock_active(monkeypatch) -> None:
    monkeypatch.setattr(settings, "signal_api_lock_enabled", True)

    consumer = MagicMock()
    consumer.receive.return_value = [_market_message("m1"), _market_message("m2")]
    service = MagicMock()
    service.process = AsyncMock()
    event_bus = MagicMock()

    processed = await run_enrichment_cycle(
        consumer=consumer,
        service=service,
        event_bus=event_bus,
        open_position_counter=lambda: 5,
    )

    assert processed == 0
    service.process.assert_not_called()
    consumer.delete.assert_not_called()


@pytest.mark.asyncio
async def test_run_enrichment_cycle_processes_all_messages_when_lock_is_idle(monkeypatch) -> None:
    monkeypatch.setattr(settings, "signal_api_lock_enabled", True)

    consumer = MagicMock()
    consumer.receive.return_value = [
        _market_message("m1"),
        _market_message("m2"),
        _market_message("m3"),
    ]
    service = MagicMock()
    service.process = AsyncMock(return_value=MagicMock())
    event_bus = MagicMock()

    processed = await run_enrichment_cycle(
        consumer=consumer,
        service=service,
        event_bus=event_bus,
        open_position_counter=lambda: 0,
    )

    assert processed == 3
    assert service.process.await_count == 3
    assert consumer.delete.call_count == 3
