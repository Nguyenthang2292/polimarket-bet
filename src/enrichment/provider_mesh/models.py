from __future__ import annotations

from dataclasses import dataclass, field
from typing import Generic, TypeVar

T = TypeVar("T")


@dataclass(frozen=True, slots=True)
class DegradeMetadata:
    degraded: bool = False
    missing_sources: tuple[str, ...] = ()
    penalty_applied: float = 0.0
    fallback_used: bool = False
    cache_state: str | None = None
    selected_key: str | None = None
    hedged: bool = False
    attempt_count: int = 1
    timeout_budget_remaining_ms: int | None = None


@dataclass(frozen=True, slots=True)
class ProviderResult(Generic[T]):
    value: T
    metadata: DegradeMetadata = field(default_factory=DegradeMetadata)


@dataclass(frozen=True, slots=True)
class RoutedCallOutcome(Generic[T]):
    value: T
    selected_key: str
    attempt_count: int
    hedged: bool
