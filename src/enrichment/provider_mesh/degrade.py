from __future__ import annotations

from typing import Iterable

from src.enrichment.provider_mesh.models import DegradeMetadata

_DEFAULT_PENALTIES: dict[str, float] = {
    "grok": 0.18,
    "gemini_search": 0.08,
    "serp_gemini": 0.08,
    "serp": 0.08,
    "gemini": 0.08,
}


def _clamp(value: float, lower: float, upper: float) -> float:
    return max(lower, min(upper, value))


class DegradeEvaluator:
    def __init__(
        self,
        *,
        penalties: dict[str, float] | None = None,
        max_penalty: float = 0.35,
    ) -> None:
        self._penalties = dict(_DEFAULT_PENALTIES)
        if penalties:
            self._penalties.update({key: max(float(value), 0.0) for key, value in penalties.items()})
        self._max_penalty = max(float(max_penalty), 0.0)

    def penalty_for(self, missing_sources: Iterable[str]) -> float:
        seen: set[str] = set()
        penalty = 0.0
        for source in missing_sources:
            item = str(source).strip()
            if not item or item in seen:
                continue
            seen.add(item)
            penalty += self._penalties.get(item, 0.0)
        return min(penalty, self._max_penalty)

    def apply_confidence(self, raw_confidence: float, missing_sources: Iterable[str]) -> float:
        penalty = self.penalty_for(missing_sources)
        return _clamp(float(raw_confidence) - penalty, 0.05, 0.99)

    def metadata(
        self,
        *,
        missing_sources: Iterable[str] = (),
        fallback_used: bool = False,
        cache_state: str | None = None,
        selected_key: str | None = None,
        hedged: bool = False,
        attempt_count: int = 1,
        timeout_budget_remaining_ms: int | None = None,
    ) -> DegradeMetadata:
        normalized: tuple[str, ...] = tuple(sorted({item.strip() for item in missing_sources if item.strip()}))
        penalty = self.penalty_for(normalized)
        return DegradeMetadata(
            degraded=bool(normalized) or bool(fallback_used),
            missing_sources=normalized,
            penalty_applied=penalty,
            fallback_used=bool(fallback_used),
            cache_state=cache_state,
            selected_key=selected_key,
            hedged=bool(hedged),
            attempt_count=max(int(attempt_count), 1),
            timeout_budget_remaining_ms=timeout_budget_remaining_ms,
        )
