from __future__ import annotations

import threading
from typing import Protocol


class PositionCloseCoordinator(Protocol):
    def is_token_closing(self, token_id: str) -> bool: ...
    def is_market_closing(self, market_id: str) -> bool: ...
    def try_acquire(self, token_id: str, market_id: str | None, reason: str) -> bool: ...
    def release(self, token_id: str, market_id: str | None) -> None: ...


class InMemoryPositionCloseCoordinator:
    """
    Thread-safe coordinator to prevent multiple services (TP, Revalidation) 
    from closing the same position or market concurrently.
    """
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._closing_tokens: dict[str, str] = {}  # token_id -> reason
        self._closing_markets: dict[str, str] = {}  # market_id -> reason

    def is_token_closing(self, token_id: str) -> bool:
        with self._lock:
            return token_id in self._closing_tokens

    def is_market_closing(self, market_id: str) -> bool:
        with self._lock:
            return market_id in self._closing_markets

    def try_acquire(self, token_id: str, market_id: str | None, reason: str) -> bool:
        with self._lock:
            if token_id in self._closing_tokens:
                return False
            if market_id and market_id in self._closing_markets:
                return False
            
            self._closing_tokens[token_id] = reason
            if market_id:
                self._closing_markets[market_id] = reason
            return True

    def release(self, token_id: str, market_id: str | None) -> None:
        with self._lock:
            self._closing_tokens.pop(token_id, None)
            if market_id:
                self._closing_markets.pop(market_id, None)
