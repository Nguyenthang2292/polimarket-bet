from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
import logging
from typing import Any

from src.multi_agent.event_bus import EventBus
from src.multi_agent.overlap_models import MarketCandidate
from src.wallet_copy.models import NewPositionEvent

_logger = logging.getLogger(__name__)


@dataclass
class CopycatSignalProviderConfig:
    min_wallet_score: float = 60.0
    max_buffer_size: int = 100
    event_type: str = "NewPositionEvent"


class CopycatSignalProvider:
    SOURCE_AGENT = "copycat"

    def __init__(
        self,
        *,
        event_bus: EventBus,
        config: CopycatSignalProviderConfig | None = None,
    ) -> None:
        self._config = config or CopycatSignalProviderConfig()
        self._buffer: deque[NewPositionEvent] = deque()
        self._event_bus = event_bus
        self._event_bus.subscribe(self._config.event_type, self._handle_event)

    async def __call__(self) -> dict[str, Any] | None:
        if not self._buffer:
            _logger.debug("copycat_provider buffer_empty")
            return None

        events = list(self._buffer)
        self._buffer.clear()
        _logger.info("copycat_provider_candidates_drained=%s", len(events))
        best = max(events, key=self._score_event)

        return {
            **self._event_to_signal(best),
        }

    async def get_candidates(self) -> list[MarketCandidate]:
        events = self._best_events_by_market(list(self._buffer))
        candidates = [
            MarketCandidate(
                market_id=event.market_id,
                source_agent=self.SOURCE_AGENT,
                base_score=self._score_event(event),
                yes_price=event.entry_price,
                metadata={
                    **self._event_to_signal(event),
                    "token_id": event.token_id,
                    "detected_at": event.detected_at.isoformat(),
                    "wallet_score": float(event.wallet_score),
                },
            )
            for event in events
        ]
        candidates.sort(key=lambda item: item.base_score, reverse=True)
        return candidates

    async def pop_signal_for_market(self, market_id: str) -> dict[str, Any] | None:
        target = str(market_id).strip()
        if not target:
            return None
        matches = [event for event in self._buffer if event.market_id == target]
        if not matches:
            return None
        best = max(matches, key=self._score_event)
        self._buffer = deque(event for event in self._buffer if event is not best)
        return self._event_to_signal(best)

    def _handle_event(self, event: Any) -> None:
        parsed = _coerce_new_position_event(event)
        if parsed is None:
            return
        if parsed.wallet_score < self._config.min_wallet_score:
            _logger.debug(
                "copycat_provider event_dropped_below_min_score wallet=%s score=%.1f min=%.1f",
                getattr(parsed, "wallet_address", "?"),
                parsed.wallet_score,
                self._config.min_wallet_score,
            )
            return

        max_size = max(int(self._config.max_buffer_size), 1)
        if len(self._buffer) >= max_size:
            _logger.debug("copycat_provider buffer_overflow max_size=%s dropping_oldest", max_size)
            self._buffer.popleft()
        self._buffer.append(parsed)

    @staticmethod
    def _score_event(event: NewPositionEvent) -> float:
        return float(event.wallet_score) * float(event.size_usdc)

    @classmethod
    def _best_events_by_market(cls, events: list[NewPositionEvent]) -> list[NewPositionEvent]:
        best_by_market: dict[str, NewPositionEvent] = {}
        for event in events:
            current = best_by_market.get(event.market_id)
            if current is None or cls._score_event(event) > cls._score_event(current):
                best_by_market[event.market_id] = event
        return list(best_by_market.values())

    @staticmethod
    def _event_to_signal(event: NewPositionEvent) -> dict[str, Any]:
        return {
            "market_id": event.market_id,
            "direction": event.side,
            "confidence": _clamp(event.wallet_score / 100.0, 0.0, 1.0),
            "size": float(event.size_usdc),
            "wallet": event.wallet_address,
        }


def _coerce_new_position_event(value: Any) -> NewPositionEvent | None:
    if isinstance(value, NewPositionEvent):
        return value
    if isinstance(value, dict):
        payload = value
    elif hasattr(value, "__dict__"):
        payload = dict(value.__dict__)
    else:
        return None

    wallet = str(payload.get("wallet_address") or "").strip()
    market_id = str(payload.get("market_id") or "").strip()
    token_id = str(payload.get("token_id") or "").strip()
    side_raw = str(payload.get("side") or "YES").strip().upper()
    side = "NO" if side_raw == "NO" else "YES"
    if not wallet or not market_id:
        return None

    detected = payload.get("detected_at")
    if not isinstance(detected, datetime):
        detected = datetime.now(timezone.utc)
    resolve_time = payload.get("resolve_time")
    if resolve_time is not None and not isinstance(resolve_time, datetime):
        resolve_time = None

    return NewPositionEvent(
        wallet_address=wallet,
        market_id=market_id,
        token_id=token_id,
        side=side,
        size_usdc=_to_float(payload.get("size_usdc"), 0.0),
        entry_price=_to_float(payload.get("entry_price"), 0.0),
        detected_at=detected,
        wallet_score=_to_float(payload.get("wallet_score"), 0.0),
        resolve_time=resolve_time,
    )


def _to_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))
