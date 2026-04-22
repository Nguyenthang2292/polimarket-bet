from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Callable

import boto3

from .models import AgentSignal, ConsensusDecision


def _to_decimal(value: Any) -> Any:
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, list):
        return [_to_decimal(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _to_decimal(inner) for key, inner in value.items()}
    return value


class SignalHistoryRepository:
    def __init__(
        self,
        *,
        table_name: str,
        region: str,
        signal_ttl_days: int = 30,
        table: Any | None = None,
        now_provider: Callable[[], datetime] | None = None,
    ) -> None:
        self._ttl_days = max(int(signal_ttl_days), 1)
        self._now = now_provider or (lambda: datetime.now(timezone.utc))
        self._table = table or boto3.resource("dynamodb", region_name=region).Table(table_name)

    def _ttl_epoch(self) -> int:
        return int((self._now() + timedelta(days=self._ttl_days)).timestamp())

    async def save_signal(self, agent_name: str, signal: AgentSignal) -> None:
        item = {
            "pk": f"SIGNAL#{signal.market_id}",
            "sk": f"{agent_name}#{signal.timestamp.isoformat()}",
            "agent_name": str(agent_name),
            "market_id": signal.market_id,
            "direction": signal.direction.value,
            "confidence": signal.confidence,
            "size": signal.size,
            "timestamp": signal.timestamp.isoformat(),
            "metadata": signal.metadata,
            "consensus_reached": False,
            "ttl": self._ttl_epoch(),
        }
        await asyncio.to_thread(self._table.put_item, Item=_to_decimal(item))

    async def save_consensus(self, decision: ConsensusDecision) -> None:
        item = {
            "pk": f"CONSENSUS#{decision.market_id}",
            "sk": decision.timestamp.isoformat(),
            "agent_name": "ensemble",
            "market_id": decision.market_id,
            "direction": decision.direction.value,
            "confidence": decision.avg_confidence,
            "size": decision.ensemble_size,
            "timestamp": decision.timestamp.isoformat(),
            "contributing_agents": list(decision.contributing_agents),
            "consensus_reached": True,
            "ttl": self._ttl_epoch(),
        }
        await asyncio.to_thread(self._table.put_item, Item=_to_decimal(item))
