from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from .overlap_models import MarketCandidate


@runtime_checkable
class FocusAwareProvider(Protocol):
    async def get_candidates(self) -> list[MarketCandidate]:
        """Return full eligible market pool for overlap coordination."""
        ...

    async def __call__(self) -> Any:
        """Return provider-specific runtime output."""
        ...
