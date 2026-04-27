from __future__ import annotations

from typing import Any, Protocol, Sequence, runtime_checkable

from src.ingestion.gamma_client import RawMarket

from .overlap_models import MarketCandidate


@runtime_checkable
class FocusAwareProvider(Protocol):
    async def get_candidates(
        self,
        pool: Sequence[RawMarket] | None = None,
    ) -> list[MarketCandidate]:
        """Return full eligible market pool for overlap coordination."""
        ...

    async def __call__(self) -> Any:
        """Return provider-specific runtime output."""
        ...
