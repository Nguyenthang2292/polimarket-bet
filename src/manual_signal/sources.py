from __future__ import annotations

import asyncio
import re
import structlog

from src.enrichment.gemini_text_client import GeminiTextClient
from src.enrichment.provider_mesh.models import DegradeMetadata
from src.enrichment.grok_client import GrokClient
from src.enrichment.pytrends_adapter import PyTrendsAdapter
from src.enrichment.serp_client import SerpApiClient
from src.manual_signal.models import MatchInput, SourceResult


logger = structlog.get_logger()

# Bump this when _build_analysis_prompt changes to invalidate Gemini synth cache.
_SERP_SYNTH_CACHE_V = "v1"

# Multiple fallback patterns for WINNER field — Grok/Gemini may use markdown bold,
# alternate casing, or Vietnamese labels when returning narrative responses.
_WINNER_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"^\s*\*{0,2}WINNER\*{0,2}\s*:\s*(.+?)\s*$", re.IGNORECASE | re.MULTILINE),
    re.compile(r"^\s*\*{0,2}(?:Du doan|Prediction|Ket qua|Result)\*{0,2}\s*:\s*(.+?)\s*$", re.IGNORECASE | re.MULTILINE),
    re.compile(r"\bwinner\s+(?:is\s+)?:?\s*([^\n,\.]+)", re.IGNORECASE),
    re.compile(r"\b(?:will win|se thang|chien thang)\b[^.]*?([A-Z][A-Za-z\s]+?)(?:\s|,|\.|$)", re.MULTILINE),
]
_CONFIDENCE_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"^\s*\*{0,2}CONFIDENCE\*{0,2}\s*:\s*(.+?)\s*$", re.IGNORECASE | re.MULTILINE),
    re.compile(r"^\s*\*{0,2}(?:Do tin|Confidence level|Xac suat)\*{0,2}\s*:\s*(.+?)\s*$", re.IGNORECASE | re.MULTILINE),
]
_REASONING_PATTERN = re.compile(r"^\s*\*{0,2}REASONING\*{0,2}\s*:\s*(.+)$", flags=re.IGNORECASE | re.MULTILINE | re.DOTALL)


def _build_analysis_prompt(
    match: MatchInput,
    is_binary: bool = True,
    sport: str | None = None,
) -> str:
    sport_label = sport if sport else "sports"

    if is_binary:
        winner_options = f'"{match.home_team}" or "{match.away_team}"'
        outcome_note = (
            "IMPORTANT: This is a BINARY outcome match — "
            f"either {match.home_team} wins or {match.away_team} wins. "
            "There is NO draw/tie possibility."
        )
    else:
        winner_options = f'"{match.home_team}", "{match.away_team}", or "Draw"'
        outcome_note = "This match may end in a draw."

    return (
        "IMPORTANT: You MUST reply using EXACTLY this format. Do not add any other text before these three lines:\n\n"
        f"WINNER: [exactly one of: {winner_options}]\n"
        "CONFIDENCE: [number between 0.0 and 1.0]\n"
        "REASONING: [2-3 sentence summary]\n\n"
        "---\n"
        f"Analyze this {sport_label} match and predict the result:\n"
        f"Match: {match.home_team} vs {match.away_team}\n"
        f"League/Competition: {match.league}\n\n"
        f"{outcome_note}\n\n"
        f"Based on current form, head-to-head record, key player/roster availability, "
        f"recent performance trends, and any other relevant factors, "
        f"which side is more likely to win: {winner_options}?\n\n"
        "Remember: respond ONLY with the three-line format above."
    )


def _extract_pattern(pattern: re.Pattern[str], text: str) -> str | None:
    m = pattern.search(text)
    if m is None:
        return None
    value = m.group(1).strip()
    return value or None


def _extract_first(patterns: list[re.Pattern[str]], text: str) -> str | None:
    for pattern in patterns:
        value = _extract_pattern(pattern, text)
        if value:
            return value
    return None


def _heuristic_winner(text: str, match: MatchInput) -> str | None:
    """Last-resort: look for team name near win-related keywords."""
    win_keywords = re.compile(
        r"\b(?:win|wins|winner|victory|prevail|beat|defeat|thang|chien thang)\b",
        re.IGNORECASE,
    )
    home = match.home_team.strip()
    away = match.away_team.strip()
    home_l = home.casefold()
    away_l = away.casefold()

    for win_match in win_keywords.finditer(text):
        start = max(0, win_match.start() - 120)
        end = min(len(text), win_match.end() + 120)
        window = text[start:end].casefold()
        home_count = window.count(home_l)
        away_count = window.count(away_l)
        if home_count > away_count:
            return home
        if away_count > home_count:
            return away

    # Fallback: whichever team name appears more in the full text
    full = text.casefold()
    if full.count(home_l) > full.count(away_l):
        return home
    if full.count(away_l) > full.count(home_l):
        return away
    return None


def _parse_confidence(raw_confidence: str | None) -> float:
    if raw_confidence is None:
        return 0.0
    candidate = raw_confidence.strip()
    if not candidate:
        return 0.0
    percentage = "%" in candidate
    number_match = re.search(r"-?\d+(?:\.\d+)?", candidate)
    if number_match is None:
        return 0.0
    value = float(number_match.group(0))
    if percentage or value > 1.0:
        value /= 100.0
    return max(0.0, min(1.0, value))


def _normalize_winner(raw_winner: str | None, match: MatchInput) -> str | None:
    if raw_winner is None:
        return None
    text = raw_winner.strip().strip('"').strip("'")
    if not text:
        return None
    lowered = text.casefold()
    if "draw" in lowered:
        return "Draw"
    home = match.home_team.strip()
    away = match.away_team.strip()
    home_l = home.casefold()
    away_l = away.casefold()
    if lowered in {"home", "team a", "1"}:
        return home
    if lowered in {"away", "team b", "2"}:
        return away
    if home_l in lowered:
        return home
    if away_l in lowered:
        return away
    return text


def _parse_source_result(source: str, weight: float, raw: str, match: MatchInput) -> SourceResult:
    raw_winner = _extract_first(_WINNER_PATTERNS, raw)
    raw_confidence = _extract_first(_CONFIDENCE_PATTERNS, raw)
    raw_reasoning = _extract_pattern(_REASONING_PATTERN, raw)
    winner = _normalize_winner(raw_winner, match)
    if winner is None:
        winner = _heuristic_winner(raw, match)
    confidence = _parse_confidence(raw_confidence)
    reasoning = (raw_reasoning or "").strip()
    if not reasoning:
        reasoning = raw.strip()[:1200]
    if winner is None:
        return SourceResult(
            source=source,
            weight=weight,
            predicted_winner=None,
            reasoning=reasoning,
            confidence=confidence,
            error="Unable to parse WINNER field",
        )
    return SourceResult(
        source=source,
        weight=weight,
        predicted_winner=winner,
        reasoning=reasoning,
        confidence=confidence,
        error=None,
    )


def _read_client_metadata(client: object | None) -> DegradeMetadata | None:
    if client is None:
        return None
    metadata = getattr(client, "last_metadata", None)
    if isinstance(metadata, DegradeMetadata):
        return metadata
    return None


def _merge_metadata(*metadata_items: DegradeMetadata | None) -> DegradeMetadata | None:
    valid = [item for item in metadata_items if item is not None]
    if not valid:
        return None

    missing_sources: set[str] = set()
    penalty = 0.0
    fallback_used = False
    degraded = False
    for item in valid:
        missing_sources.update(item.missing_sources)
        penalty += item.penalty_applied
        fallback_used = fallback_used or item.fallback_used
        degraded = degraded or item.degraded

    return DegradeMetadata(
        degraded=degraded,
        missing_sources=tuple(sorted(missing_sources)),
        penalty_applied=min(penalty, 0.35),
        fallback_used=fallback_used,
        cache_state=valid[-1].cache_state,
        selected_key=valid[-1].selected_key,
        hedged=any(item.hedged for item in valid),
        attempt_count=max(item.attempt_count for item in valid),
        timeout_budget_remaining_ms=valid[-1].timeout_budget_remaining_ms,
    )


def _apply_metadata(result: SourceResult, metadata: DegradeMetadata | None) -> SourceResult:
    if metadata is None:
        return result
    adjusted_confidence = max(0.0, min(1.0, result.confidence - metadata.penalty_applied))
    return SourceResult(
        source=result.source,
        weight=result.weight,
        predicted_winner=result.predicted_winner,
        reasoning=result.reasoning,
        confidence=adjusted_confidence,
        error=result.error,
        degraded=metadata.degraded,
        missing_sources=list(metadata.missing_sources),
        penalty_applied=metadata.penalty_applied,
        fallback_used=metadata.fallback_used,
    )


class GrokSignalSource:
    def __init__(self, grok_client: GrokClient | None, weight: float = 0.60) -> None:
        self._client = grok_client
        self.weight = weight

    async def predict(self, match: MatchInput) -> SourceResult:
        if self._client is None:
            return SourceResult(
                source="grok",
                weight=self.weight,
                predicted_winner=None,
                reasoning="",
                confidence=0.0,
                error="Grok client unavailable",
            )
        prompt = _build_analysis_prompt(match)
        try:
            model = await self._client.get_latest_model()
            raw = await self._client.chat_complete_with_tools(
                model=model,
                messages=[{"role": "user", "content": prompt}],
                tools=[{"type": "web_search"}, {"type": "x_search"}],
            )
            parsed = _parse_source_result("grok", self.weight, raw, match)
            return _apply_metadata(parsed, _read_client_metadata(self._client))
        except Exception as exc:
            return SourceResult(
                source="grok",
                weight=self.weight,
                predicted_winner=None,
                reasoning="",
                confidence=0.0,
                error=f"{type(exc).__name__}: {exc}",
            )


class GeminiSignalSource:
    def __init__(self, gemini_client: GeminiTextClient | None, weight: float = 0.20) -> None:
        self._client = gemini_client
        self.weight = weight

    async def predict(self, match: MatchInput) -> SourceResult:
        if self._client is None:
            return SourceResult(
                source="gemini",
                weight=self.weight,
                predicted_winner=None,
                reasoning="",
                confidence=0.0,
                error="Gemini client unavailable",
            )
        prompt = _build_analysis_prompt(match)
        try:
            raw = await self._complete_with_search_failover(prompt)
            parsed = _parse_source_result("gemini", self.weight, raw, match)
            return _apply_metadata(parsed, _read_client_metadata(self._client))
        except Exception as exc:
            return SourceResult(
                source="gemini",
                weight=self.weight,
                predicted_winner=None,
                reasoning="",
                confidence=0.0,
                error=f"{type(exc).__name__}: {exc}",
            )

    async def _complete_with_search_failover(self, prompt: str) -> str:
        if self._client is None:
            raise RuntimeError("Gemini client unavailable")

        if hasattr(self._client, "last_metadata"):
            return await self._client.complete_with_search(prompt)

        last_exc: BaseException | None = None
        max_attempts = 2
        per_attempt_timeout = 35.0

        for attempt in range(1, max_attempts + 1):
            try:
                return await asyncio.wait_for(
                    self._client.complete_with_search(prompt),
                    timeout=per_attempt_timeout,
                )
            except (asyncio.TimeoutError, TimeoutError) as exc:
                last_exc = exc
                logger.warning(
                    "manual_signal.gemini_search_timeout",
                    attempt=attempt,
                    max_attempts=max_attempts,
                    timeout_seconds=per_attempt_timeout,
                )
                if attempt >= max_attempts:
                    break
                await asyncio.sleep(0.25 * attempt)

        raise TimeoutError(f"Gemini Search timed out after {max_attempts} attempts") from last_exc


class SerpSignalSource:
    def __init__(
        self,
        serp_client: SerpApiClient | None,
        gemini_client: GeminiTextClient | None,
        pytrends_adapter: PyTrendsAdapter | None = None,
        weight: float = 0.20,
    ) -> None:
        self._serp = serp_client
        self._gemini = gemini_client
        self._pytrends = pytrends_adapter
        self.weight = weight

    async def predict(self, match: MatchInput) -> SourceResult:
        if self._serp is None:
            return SourceResult(
                source="serp",
                weight=self.weight,
                predicted_winner=None,
                reasoning="",
                confidence=0.0,
                error="SerpApi client unavailable",
            )
        if self._gemini is None:
            return SourceResult(
                source="serp",
                weight=self.weight,
                predicted_winner=None,
                reasoning="",
                confidence=0.0,
                error="Gemini client unavailable for Serp synthesis",
            )

        query = f"{match.home_team} vs {match.away_team} {match.league} prediction"
        try:
            if hasattr(self._serp, "last_metadata"):
                results = await self._serp.search_news(query)
            else:
                results = await asyncio.wait_for(self._serp.search_news(query), timeout=20.0)
            snippets = "\n".join(f"- {result.title}: {result.snippet}" for result in results[:5] if result.title or result.snippet)
            synthesis_prompt = (
                f"Dua tren cac tin tuc sau ve tran dau {match.home_team} vs {match.away_team} ({match.league}):\n\n"
                f"{snippets}\n\n"
                f"{_build_analysis_prompt(match)}"
            )
            if hasattr(self._gemini, "last_metadata"):
                _hint = f"serp_synth:{match.home_team}|{match.away_team}|{match.league}:{_SERP_SYNTH_CACHE_V}"
                raw = await self._gemini.complete(synthesis_prompt, cache_key_hint=_hint)
            else:
                raw = await asyncio.wait_for(self._gemini.complete(synthesis_prompt), timeout=15.0)
            parsed = _parse_source_result("serp", self.weight, raw, match)
            metadata = _merge_metadata(
                _read_client_metadata(self._serp),
                _read_client_metadata(self._gemini),
            )
            return _apply_metadata(parsed, metadata)
        except Exception as exc:
            fallback = await self._try_pytrends_fallback(match)
            if fallback is not None:
                return fallback
            return SourceResult(
                source="serp",
                weight=self.weight,
                predicted_winner=None,
                reasoning="",
                confidence=0.0,
                error=f"{type(exc).__name__}: {exc}",
            )

    async def _try_pytrends_fallback(self, match: MatchInput) -> SourceResult | None:
        if self._pytrends is None or self._gemini is None:
            return None
        try:
            keywords = [match.home_team, match.away_team, match.league]
            trend_context = await self._pytrends.get_trend_context(keywords)
            if trend_context.is_empty:
                return None
            synthesis_prompt = (
                f"Dua tren du lieu Google Trends ve tran dau "
                f"{match.home_team} vs {match.away_team} ({match.league}):\n\n"
                f"{trend_context.summary}\n\n"
                f"{_build_analysis_prompt(match)}"
            )
            _hint = f"serp_pytrends:{match.home_team}|{match.away_team}|{match.league}:{_SERP_SYNTH_CACHE_V}"
            if hasattr(self._gemini, "last_metadata"):
                raw = await self._gemini.complete(synthesis_prompt, cache_key_hint=_hint)
            else:
                raw = await asyncio.wait_for(self._gemini.complete(synthesis_prompt), timeout=15.0)
            parsed = _parse_source_result("serp", self.weight, raw, match)
            pytrends_meta = DegradeMetadata(
                degraded=True,
                missing_sources=("serp",),
                penalty_applied=0.08,
                fallback_used=True,
                cache_state="miss",
            )
            return _apply_metadata(parsed, _merge_metadata(pytrends_meta, _read_client_metadata(self._gemini)))
        except Exception:
            return None
