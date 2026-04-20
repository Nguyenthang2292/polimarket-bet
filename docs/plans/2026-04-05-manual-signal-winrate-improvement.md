# Manual Signal Win Rate Improvement — Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Tăng win rate manual signal từ 50–60% lên 65–70% bằng cách fix correlated error, thêm Polymarket odds gate, và Live Bet Discovery.

**Architecture:** 4 phases độc lập — Phase 1 fix prompt (không cần API mới), Phase 2 thêm `PolymarketMarketLookup` chạy parallel với AI sources, Phase 3 cập nhật GUI hiển thị odds + warning, Phase 4 thêm `LiveBetScanner` + "Find Live Bets" button.

**Tech Stack:** Python 3.12, asyncio, httpx, DearPyGUI, pytest, existing `PolymarketClient` (Gamma API)

**Design doc:** `docs/design-manual-signal-winrate-improvement.md`

---

## Phase 1 — F4: Sport-agnostic Binary Prompts

> **Tại sao làm trước:** Zero new dependencies. Fixes ngay lập tức vấn đề "Draw" prompt cho Esport/NFL/Tennis. Impact cao, effort thấp.

### Task 1: Fix `_build_analysis_prompt()` — binary-aware, remove "football" hardcode

**Files:**

- Modify: `src/manual_signal/sources.py` (function `_build_analysis_prompt` ~line 27)
- Test: `tests/manual_signal/test_sources.py`

---

**Step 1: Viết failing test cho binary prompt**

Mở `tests/manual_signal/test_sources.py`, thêm:

```python
from src.manual_signal.models import MatchInput
from src.manual_signal.sources import _build_analysis_prompt


def _make_match(home: str = "T1", away: str = "G2", league: str = "LCK") -> MatchInput:
    return MatchInput(raw=f"{home} vs {away} / {league}", home_team=home, away_team=away, league=league, slug="t1-vs-g2")


def test_binary_prompt_excludes_draw():
    prompt = _build_analysis_prompt(_make_match(), is_binary=True)
    assert "Draw" not in prompt
    assert "draw" not in prompt.lower() or "NO draw" in prompt


def test_binary_prompt_excludes_football_hardcode():
    prompt = _build_analysis_prompt(_make_match(), is_binary=True)
    assert "football match" not in prompt.lower()


def test_binary_prompt_includes_both_teams():
    prompt = _build_analysis_prompt(_make_match(home="Chiefs", away="Ravens"), is_binary=True)
    assert "Chiefs" in prompt
    assert "Ravens" in prompt


def test_binary_prompt_winner_options_no_draw():
    prompt = _build_analysis_prompt(_make_match(home="Djokovic", away="Alcaraz"), is_binary=True)
    assert '"Djokovic" or "Alcaraz"' in prompt


def test_three_way_prompt_includes_draw():
    prompt = _build_analysis_prompt(_make_match(home="Arsenal", away="Chelsea"), is_binary=False)
    assert "Draw" in prompt


def test_sport_label_injected():
    prompt = _build_analysis_prompt(_make_match(), is_binary=True, sport="esports")
    assert "esports" in prompt


def test_default_is_binary_true():
    # Default phải là binary (safe default cho user case)
    prompt = _build_analysis_prompt(_make_match())
    assert "Draw" not in prompt or "NO draw" in prompt
```

**Step 2: Chạy để verify fail**

```bash
cd /c/Users/Admin/Desktop/i-ching/polimarket-bet
python -m pytest tests/manual_signal/test_sources.py::test_binary_prompt_excludes_draw -v
```

Expected: `FAILED` — `_build_analysis_prompt` chưa nhận `is_binary` parameter.

---

**Step 3: Implement binary-aware prompt**

Trong `src/manual_signal/sources.py`, thay hàm `_build_analysis_prompt` hiện tại:

```python
def _build_analysis_prompt(
    match: MatchInput,
    is_binary: bool = True,
    sport: str | None = None,
) -> str:
    sport_label = sport if sport else "sports"

    if is_binary:
        winner_options = f'"{match.home_team}" or "{match.away_team}"'
        outcome_note = (
            f"IMPORTANT: This is a BINARY outcome match — "
            f"either {match.home_team} wins or {match.away_team} wins. "
            f"There is NO draw/tie possibility."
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
```

**Step 4: Chạy tất cả test trong file**

```bash
python -m pytest tests/manual_signal/test_sources.py -v
```

Expected: Tất cả test mới PASS. Không có regression.

---

**Step 5: Commit**

```bash
git add src/manual_signal/sources.py tests/manual_signal/test_sources.py
git commit -m "feat(manual-signal): binary-aware prompt — remove Draw/football hardcode

- _build_analysis_prompt now accepts is_binary=True (default) and sport param
- Binary prompt explicitly states NO draw/tie possibility
- Removes football hardcode — now uses generic 'sports match'
- Fixes correlated error source: AI was distributing probability mass to Draw for Esport/NFL"
```

---

## Phase 2 — F1 + F3: Polymarket Market Lookup & Odds Soft Gate

> **Tại sao quan trọng:** Polymarket odds là nguồn signal genuinely independent — tiền thật của sharp bettors, không phải LLM reasoning từ cùng web sources.

### Task 2: Thêm `MarketLookupResult` vào models

**Files:**

- Modify: `src/manual_signal/models.py`
- Test: `tests/manual_signal/test_sources.py` (chỉ verify import, no logic test needed)

---

**Step 1: Viết test import**

```python
# tests/manual_signal/test_sources.py — thêm vào cuối file:

def test_market_lookup_result_importable():
    from src.manual_signal.models import MarketLookupResult
    result = MarketLookupResult(
        market_id="abc123",
        market_question="Chiefs vs Ravens?",
        market_type="binary",
        home_odds=0.72,
        away_odds=0.28,
        odds_filter="PASS",
        warning=None,
    )
    assert result.odds_filter == "PASS"
```

**Step 2: Chạy để verify fail**

```bash
python -m pytest tests/manual_signal/test_sources.py::test_market_lookup_result_importable -v
```

Expected: `FAILED` — `MarketLookupResult` chưa tồn tại.

---

**Step 3: Thêm dataclasses vào `src/manual_signal/models.py`**

Thêm import ở đầu file:

```python
from typing import Literal
```

Thêm vào cuối file (sau `ManualSignalReport`):

```python
@dataclass(slots=True)
class MarketLookupResult:
    market_id: str | None
    market_question: str | None
    market_type: Literal["binary", "three_way", "unknown"]
    home_odds: float | None
    away_odds: float | None
    odds_filter: Literal["PASS", "CAUTION", "BLOCK"]
    warning: str | None


@dataclass(slots=True)
class LiveBetCandidate:
    market_id: str
    question: str
    home_team: str
    away_team: str
    sport: str
    home_odds: float
    away_odds: float
    leading_team: str
    leading_odds: float
    elapsed_pct: float
    liquidity: float
```

Cũng thêm Polymarket fields vào `WinnerPrediction` (cần có default để không break existing code):

```python
@dataclass(slots=True)
class WinnerPrediction:
    recommended_team: str
    weighted_score: float
    sources: list[SourceResult]
    sources_agreement: str
    polymarket_odds: float | None = None
    polymarket_odds_filter: Literal["PASS", "CAUTION", "BLOCK"] | None = None
    polymarket_market_type: Literal["binary", "three_way", "unknown"] | None = None
    polymarket_warning: str | None = None
```

Và thêm field vào `ManualSignalReport`:

```python
@dataclass(slots=True)
class ManualSignalReport:
    match_input: MatchInput
    winner_prediction: WinnerPrediction
    iching_verdict: str
    iching_interpretation: str
    sizing_advice: ManualSizingAdvice
    generated_at: datetime
    errors: list[str] = field(default_factory=list)
    market_lookup: "MarketLookupResult | None" = None
```

**Step 4: Chạy tất cả existing manual signal tests**

```bash
python -m pytest tests/manual_signal/ -v
```

Expected: Tất cả PASS (default fields không break existing tests).

---

**Step 5: Commit**

```bash
git add src/manual_signal/models.py tests/manual_signal/test_sources.py
git commit -m "feat(manual-signal): add MarketLookupResult, LiveBetCandidate models

- MarketLookupResult: holds Polymarket search result + odds filter decision
- LiveBetCandidate: holds live bet data for GUI display
- WinnerPrediction: add optional polymarket_* fields (default None — no breaking change)
- ManualSignalReport: add optional market_lookup field"
```

---

### Task 3: Tạo `PolymarketMarketLookup` class

**Files:**

- Create: `src/manual_signal/market_lookup.py`
- Create: `tests/manual_signal/test_market_lookup.py`

---

**Step 1: Viết failing tests**

Tạo `tests/manual_signal/test_market_lookup.py`:

```python
from __future__ import annotations

import pytest
from unittest.mock import AsyncMock, patch

from src.manual_signal.models import MatchInput, MarketLookupResult
from src.manual_signal.market_lookup import PolymarketMarketLookup


def _make_match(home: str = "Chiefs", away: str = "Ravens", league: str = "NFL") -> MatchInput:
    return MatchInput(
        raw=f"{home} vs {away} / {league}",
        home_team=home,
        away_team=away,
        league=league,
        slug=f"{home.lower()}-vs-{away.lower()}",
    )


# --- _apply_odds_filter ---

def test_odds_filter_block():
    lookup = PolymarketMarketLookup()
    assert lookup._apply_odds_filter(0.30) == "BLOCK"
    assert lookup._apply_odds_filter(0.44) == "BLOCK"


def test_odds_filter_caution():
    lookup = PolymarketMarketLookup()
    assert lookup._apply_odds_filter(0.45) == "CAUTION"
    assert lookup._apply_odds_filter(0.54) == "CAUTION"


def test_odds_filter_pass():
    lookup = PolymarketMarketLookup()
    assert lookup._apply_odds_filter(0.55) == "PASS"
    assert lookup._apply_odds_filter(0.80) == "PASS"


# --- _classify_market ---

def test_classify_binary():
    lookup = PolymarketMarketLookup()
    market = {"outcomes": '["Chiefs", "Ravens"]', "outcomePrices": '["0.72", "0.28"]'}
    assert lookup._classify_market(market) == "binary"


def test_classify_three_way():
    lookup = PolymarketMarketLookup()
    market = {"outcomes": '["Arsenal", "Draw", "Chelsea"]', "outcomePrices": '["0.40", "0.20", "0.40"]'}
    assert lookup._classify_market(market) == "three_way"


def test_classify_unknown_on_bad_data():
    lookup = PolymarketMarketLookup()
    market = {"outcomes": None}
    assert lookup._classify_market(market) == "unknown"


# --- _score_market_match ---

def test_score_exact_team_match():
    lookup = PolymarketMarketLookup()
    match = _make_match(home="Chiefs", away="Ravens")
    market = {"question": "Will the Chiefs beat the Ravens?"}
    score = lookup._score_market_match(market, match)
    assert score > 0.5


def test_score_no_match():
    lookup = PolymarketMarketLookup()
    match = _make_match(home="Chiefs", away="Ravens")
    market = {"question": "Will it rain in Paris tomorrow?"}
    score = lookup._score_market_match(market, match)
    assert score == 0.0


# --- lookup() integration ---

@pytest.mark.asyncio
async def test_lookup_returns_not_found_on_empty_response():
    lookup = PolymarketMarketLookup()
    with patch("src.manual_signal.market_lookup.httpx.AsyncClient") as mock_client_cls:
        mock_client = AsyncMock()
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)
        mock_response = AsyncMock()
        mock_response.status_code = 200
        mock_response.json.return_value = []
        mock_client.get = AsyncMock(return_value=mock_response)
        mock_client_cls.return_value = mock_client

        result = await lookup.lookup(_make_match())

    assert result.market_id is None
    assert result.odds_filter == "PASS"  # No data → don't block


@pytest.mark.asyncio
async def test_lookup_returns_block_when_odds_low():
    lookup = PolymarketMarketLookup()
    fake_market = {
        "id": "mkt-123",
        "question": "Will the Chiefs beat the Ravens in NFL?",
        "outcomes": '["Chiefs", "Ravens"]',
        "outcomePrices": '["0.30", "0.70"]',
    }
    with patch("src.manual_signal.market_lookup.httpx.AsyncClient") as mock_client_cls:
        mock_client = AsyncMock()
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)
        mock_response = AsyncMock()
        mock_response.status_code = 200
        mock_response.json.return_value = [fake_market]
        mock_client.get = AsyncMock(return_value=mock_response)
        mock_client_cls.return_value = mock_client

        result = await lookup.lookup(_make_match())

    assert result.odds_filter == "BLOCK"
    assert result.home_odds == pytest.approx(0.30)
```

**Step 2: Chạy để verify fail**

```bash
python -m pytest tests/manual_signal/test_market_lookup.py -v
```

Expected: `FAILED` — module `market_lookup` không tồn tại.

---

**Step 3: Implement `src/manual_signal/market_lookup.py`**

```python
from __future__ import annotations

import json
from typing import Literal

import httpx
import structlog

from src.manual_signal.models import MatchInput, MarketLookupResult

logger = structlog.get_logger()

GAMMA_BASE = "https://gamma-api.polymarket.com"
_DRAW_KEYWORDS = frozenset(["draw", "tie", "hoa", "nem draw"])
_LOOKUP_TIMEOUT = 10.0


class PolymarketMarketLookup:
    """Tìm Polymarket market tương ứng với một trận đấu và lấy odds."""

    def __init__(self, timeout: float = _LOOKUP_TIMEOUT) -> None:
        self._timeout = timeout

    async def lookup(self, match: MatchInput) -> MarketLookupResult:
        """
        Search Gamma API cho market khớp với trận đấu.
        Trả về MarketLookupResult với odds_filter="PASS" nếu không tìm được (fail-open).
        """
        query = f"{match.home_team} {match.away_team}"
        try:
            markets = await self._search_markets(query)
        except Exception as exc:
            logger.warning("market_lookup.search_failed", error=str(exc))
            return self._not_found()

        if not markets:
            return self._not_found()

        # Score mỗi market và chọn best match
        scored = [
            (self._score_market_match(m, match), m)
            for m in markets
        ]
        scored.sort(key=lambda x: x[0], reverse=True)
        best_score, best_market = scored[0]

        if best_score < 0.3:
            logger.info("market_lookup.no_confident_match", best_score=best_score)
            return self._not_found()

        market_type = self._classify_market(best_market)
        home_odds, away_odds = self._extract_odds(best_market)

        if home_odds is None:
            return MarketLookupResult(
                market_id=best_market.get("id"),
                market_question=best_market.get("question"),
                market_type=market_type,
                home_odds=None,
                away_odds=None,
                odds_filter="PASS",
                warning="Could not parse odds from market",
            )

        odds_filter = self._apply_odds_filter(home_odds)
        warning = None
        if market_type == "three_way":
            warning = "Market này có kết quả Hoà — đây là kèo 3 chiều. Kết quả có thể kém chính xác hơn."
        elif odds_filter == "BLOCK":
            warning = f"Polymarket odds cho {match.home_team} chỉ {home_odds:.0%} — thị trường nghiêng ngược chiều."
        elif odds_filter == "CAUTION":
            warning = f"Polymarket odds cho {match.home_team} là {home_odds:.0%} — thị trường chưa rõ ràng."

        return MarketLookupResult(
            market_id=best_market.get("id"),
            market_question=best_market.get("question"),
            market_type=market_type,
            home_odds=home_odds,
            away_odds=away_odds,
            odds_filter=odds_filter,
            warning=warning,
        )

    async def _search_markets(self, query: str) -> list[dict]:
        params = {
            "search": query,
            "active": "true",
            "closed": "false",
            "limit": "10",
        }
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            response = await client.get(f"{GAMMA_BASE}/markets", params=params)
            response.raise_for_status()
            return response.json() if isinstance(response.json(), list) else []

    def _classify_market(self, market: dict) -> Literal["binary", "three_way", "unknown"]:
        try:
            outcomes_raw = market.get("outcomes")
            if not outcomes_raw:
                return "unknown"
            outcomes = json.loads(outcomes_raw) if isinstance(outcomes_raw, str) else outcomes_raw
            if not isinstance(outcomes, list):
                return "unknown"
            return "binary" if len(outcomes) == 2 else "three_way"
        except (json.JSONDecodeError, TypeError):
            return "unknown"

    def _extract_odds(self, market: dict) -> tuple[float | None, float | None]:
        """Trả về (home_odds, away_odds) từ outcomePrices. home = index 0."""
        try:
            prices_raw = market.get("outcomePrices")
            if not prices_raw:
                return None, None
            prices = json.loads(prices_raw) if isinstance(prices_raw, str) else prices_raw
            if not isinstance(prices, list) or len(prices) < 2:
                return None, None
            return float(prices[0]), float(prices[1])
        except (json.JSONDecodeError, TypeError, ValueError):
            return None, None

    def _score_market_match(self, market: dict, match: MatchInput) -> float:
        """Score 0.0–1.0 dựa trên tần suất tên team xuất hiện trong market question."""
        question = (market.get("question") or "").lower()
        if not question:
            return 0.0
        home_lower = match.home_team.lower()
        away_lower = match.away_team.lower()
        home_found = home_lower in question
        away_found = away_lower in question
        if home_found and away_found:
            return 1.0
        if home_found or away_found:
            return 0.5
        return 0.0

    def _apply_odds_filter(self, odds: float) -> Literal["PASS", "CAUTION", "BLOCK"]:
        if odds < 0.45:
            return "BLOCK"
        if odds < 0.55:
            return "CAUTION"
        return "PASS"

    def _not_found(self) -> MarketLookupResult:
        """Fail-open: nếu không tìm được market, không block pipeline."""
        return MarketLookupResult(
            market_id=None,
            market_question=None,
            market_type="unknown",
            home_odds=None,
            away_odds=None,
            odds_filter="PASS",
            warning=None,
        )
```

**Step 4: Chạy tests**

```bash
python -m pytest tests/manual_signal/test_market_lookup.py -v
```

Expected: Tất cả PASS.

**Step 5: Chạy toàn bộ manual_signal tests để check regression**

```bash
python -m pytest tests/manual_signal/ -v
```

Expected: Tất cả PASS.

---

**Step 6: Commit**

```bash
git add src/manual_signal/market_lookup.py tests/manual_signal/test_market_lookup.py
git commit -m "feat(manual-signal): add PolymarketMarketLookup — odds soft gate

- Searches Gamma API for matching market by team names
- Classifies market: binary (2 outcomes) vs three_way (3+)
- Extracts implied probability from outcomePrices
- Soft threshold: <45% BLOCK, 45-55% CAUTION, >55% PASS
- Fail-open: returns PASS if market not found (never blocks when no data)"
```

---

### Task 4: Tích hợp Market Lookup vào Runner (Task 4 parallel)

**Files:**

- Modify: `src/manual_signal/runner.py`
- Test: `tests/manual_signal/test_runner.py`

---

**Step 1: Đọc runner.py để hiểu structure hiện tại**

```bash
cat src/manual_signal/runner.py | head -120
```

Chú ý: `ManualSignalRunner.__init__` nhận `grok_client`, `gemini_client`, `serp_client`, etc. Ta sẽ thêm optional `market_lookup` parameter.

---

**Step 2: Viết failing test**

Mở `tests/manual_signal/test_runner.py`, thêm test case:

```python
# Thêm vào file test_runner.py hiện có:

from unittest.mock import AsyncMock, MagicMock, patch
from src.manual_signal.models import MarketLookupResult
from src.manual_signal.market_lookup import PolymarketMarketLookup


def test_runner_accepts_market_lookup_param():
    """Runner phải chấp nhận optional market_lookup parameter."""
    from src.manual_signal.runner import ManualSignalRunner
    bus = MagicMock()
    lookup = PolymarketMarketLookup()
    # Không raise exception khi truyền market_lookup
    runner = ManualSignalRunner(
        bus=bus,
        grok_client=MagicMock(),
        gemini_client=MagicMock(),
        serp_client=MagicMock(),
        iching_filter=None,
        dynamo_reader=None,
        martingale_repo=None,
        market_lookup=lookup,  # NEW param
    )
    assert runner is not None


def test_runner_works_without_market_lookup():
    """market_lookup là optional — existing code không break."""
    from src.manual_signal.runner import ManualSignalRunner
    bus = MagicMock()
    runner = ManualSignalRunner(
        bus=bus,
        grok_client=MagicMock(),
        gemini_client=MagicMock(),
        serp_client=MagicMock(),
        iching_filter=None,
        dynamo_reader=None,
        martingale_repo=None,
        # market_lookup omitted
    )
    assert runner is not None
```

**Step 3: Chạy để verify fail**

```bash
python -m pytest tests/manual_signal/test_runner.py::test_runner_accepts_market_lookup_param -v
```

Expected: `FAILED` — `ManualSignalRunner.__init__` không nhận `market_lookup`.

---

**Step 4: Update `src/manual_signal/runner.py`**

Tìm `__init__` của `ManualSignalRunner` và thêm parameter `market_lookup`:

```python
# Thêm import ở đầu file
from src.manual_signal.market_lookup import PolymarketMarketLookup

# Trong __init__, thêm parameter:
def __init__(
    self,
    bus: AppEventBus,
    grok_client: GrokClient,
    gemini_client: GeminiTextClient,
    serp_client: SerpApiClient,
    iching_filter: _IChingFilterLike | None,
    dynamo_reader: DynamoReader | None,
    martingale_repo: MartingaleRepository | None,
    market_lookup: PolymarketMarketLookup | None = None,  # NEW
) -> None:
    ...
    self._market_lookup = market_lookup  # NEW
```

Trong method `_run()` (hoặc `_run_pipeline()`), sau khi parse `match_input` và trước khi aggregate, thêm parallel lookup task:

```python
# Trong _run_sources hoặc _run method — sau parse match_input:

# Publish started event (existing)
self._bus.publish(MANUAL_SIGNAL_STARTED, {"match": match_input.raw})

# Chạy AI sources (existing)
sources = await self._run_sources(match)
errors = [r.error for r in sources if r.error]
prediction = self._aggregator.aggregate(sources)

# NEW: Chạy market lookup (parallel đã xong trước aggregate)
lookup_result: MarketLookupResult | None = None
if self._market_lookup is not None:
    try:
        lookup_result = await asyncio.wait_for(
            self._market_lookup.lookup(match),
            timeout=10.0,
        )
        # Annotate prediction với Polymarket data
        prediction.polymarket_odds = lookup_result.home_odds
        prediction.polymarket_odds_filter = lookup_result.odds_filter
        prediction.polymarket_market_type = lookup_result.market_type
        prediction.polymarket_warning = lookup_result.warning
        self._bus.publish("MANUAL_SIGNAL_MARKET_LOOKUP", lookup_result)
    except asyncio.TimeoutError:
        logger.warning("market_lookup.timeout")
    except Exception as exc:
        logger.warning("market_lookup.error", error=str(exc))
```

> **Lưu ý quan trọng:** Để thực sự chạy parallel, market lookup nên được tạo `asyncio.Task` trước khi `_run_sources` chạy, rồi `await` sau. Xem chi tiết trong design doc section 4.4. Cho MVP, chạy sau `_run_sources` với 10s timeout là chấp nhận được vì sources thường xong trong 30-60s.

**Step 5: Chạy tests**

```bash
python -m pytest tests/manual_signal/ -v
```

Expected: Tất cả PASS bao gồm test mới.

---

**Step 6: Commit**

```bash
git add src/manual_signal/runner.py tests/manual_signal/test_runner.py
git commit -m "feat(manual-signal): integrate PolymarketMarketLookup into runner

- ManualSignalRunner accepts optional market_lookup param (backward compatible)
- Runs lookup after AI sources with 10s timeout (fail-safe: never blocks pipeline)
- Annotates WinnerPrediction with polymarket_odds, odds_filter, market_type
- Publishes MANUAL_SIGNAL_MARKET_LOOKUP event for GUI consumption"
```

---

## Phase 3 — GUI: Odds Display + Three-way Warning

> **Context:** GUI dùng DearPyGUI. Event `MANUAL_SIGNAL_MARKET_LOOKUP` mang `MarketLookupResult`. Panel subscribe event và render UI tương ứng.

### Task 5: Thêm Polymarket Odds Bar + Three-way Warning vào GUI Panel

**Files:**

- Modify: `src/gui/panels/manual_signal.py`
- Test: `tests/gui/test_manual_signal_panel.py`

---

**Step 1: Đọc panel hiện tại để hiểu structure**

```bash
cat src/gui/panels/manual_signal.py | head -80
```

Chú ý pattern: panel subscribe events qua `bus.subscribe(EVENT_TYPE, self._on_event)`. Render dùng `dpg.set_value(tag, text)` và `dpg.configure_item(tag, color=...)`.

---

**Step 2: Viết failing test**

Thêm vào `tests/gui/test_manual_signal_panel.py`:

```python
def test_panel_subscribes_market_lookup_event():
    """Panel phải subscribe MANUAL_SIGNAL_MARKET_LOOKUP event."""
    from src.gui.panels.manual_signal import ManualSignalPanel
    from src.gui.bus import AppEventBus
    from unittest.mock import MagicMock

    bus = AppEventBus()
    runner = MagicMock()
    panel = ManualSignalPanel(bus=bus, runner=runner, proxy=MagicMock())
    assert "MANUAL_SIGNAL_MARKET_LOOKUP" in bus._subscribers


def test_panel_has_odds_display_method():
    """Panel phải có method để update odds display."""
    from src.gui.panels.manual_signal import ManualSignalPanel
    assert hasattr(ManualSignalPanel, "_on_market_lookup")
```

**Step 3: Chạy để verify fail**

```bash
python -m pytest tests/gui/test_manual_signal_panel.py -v
```

---

**Step 4: Thêm Polymarket section vào panel**

Trong `src/gui/panels/manual_signal.py`:

**4a. Thêm tag constants** (cùng chỗ với các tag khác):

```python
_TAG_POLY_MARKET_LABEL = "manual_poly_market_label"
_TAG_POLY_ODDS_TEXT = "manual_poly_odds_text"
_TAG_POLY_FILTER_TEXT = "manual_poly_filter_text"
_TAG_POLY_WARNING_TEXT = "manual_poly_warning_text"
_TAG_POLY_WARNING_BOX = "manual_poly_warning_box"
_TAG_THREE_WAY_BANNER = "manual_three_way_banner"
```

**4b. Subscribe event** trong `__init__` hoặc `_build_ui`:

```python
bus.subscribe("MANUAL_SIGNAL_MARKET_LOOKUP", self._on_market_lookup)
```

**4c. Thêm UI section** (sau I-Ching section trong `_build_ui`):

```python
# Polymarket Odds Section
with dpg.group(tag="manual_poly_section"):
    dpg.add_text("Polymarket", color=(180, 180, 180))
    dpg.add_text("Đang tìm market...", tag=_TAG_POLY_MARKET_LABEL)
    dpg.add_text("", tag=_TAG_POLY_ODDS_TEXT)
    with dpg.group(tag=_TAG_POLY_WARNING_BOX, show=False):
        dpg.add_text("", tag=_TAG_POLY_WARNING_TEXT, wrap=400)

# Three-way warning banner (ẩn mặc định)
with dpg.group(tag=_TAG_THREE_WAY_BANNER, show=False):
    dpg.add_text(
        "⚠ Market này có kết quả Hoà — kèo 3 chiều. Kết quả có thể kém chính xác.",
        color=(255, 165, 0),  # orange
        wrap=420,
    )
```

**4d. Thêm handler**:

```python
def _on_market_lookup(self, result: "MarketLookupResult") -> None:
    if result.market_id is None:
        dpg.set_value(_TAG_POLY_MARKET_LABEL, "Không tìm thấy market tương ứng")
        dpg.set_value(_TAG_POLY_ODDS_TEXT, "")
        return

    dpg.set_value(_TAG_POLY_MARKET_LABEL, result.market_question or result.market_id)

    # Odds + filter color
    filter_colors = {
        "PASS": (0, 200, 0),      # green
        "CAUTION": (255, 200, 0), # yellow
        "BLOCK": (220, 50, 50),   # red
    }
    odds_pct = f"{result.home_odds:.0%}" if result.home_odds is not None else "N/A"
    filter_label = result.odds_filter or "N/A"
    color = filter_colors.get(filter_label, (200, 200, 200))
    dpg.set_value(_TAG_POLY_ODDS_TEXT, f"Odds: {odds_pct}  →  {filter_label}")
    dpg.configure_item(_TAG_POLY_ODDS_TEXT, color=color)

    # Warning text
    if result.warning:
        dpg.set_value(_TAG_POLY_WARNING_TEXT, result.warning)
        dpg.configure_item(_TAG_POLY_WARNING_BOX, show=True)
    else:
        dpg.configure_item(_TAG_POLY_WARNING_BOX, show=False)

    # Three-way banner
    is_three_way = result.market_type == "three_way"
    dpg.configure_item(_TAG_THREE_WAY_BANNER, show=is_three_way)
```

**Step 5: Chạy tests**

```bash
python -m pytest tests/gui/test_manual_signal_panel.py -v
```

---

**Step 6: Commit**

```bash
git add src/gui/panels/manual_signal.py tests/gui/test_manual_signal_panel.py
git commit -m "feat(gui): add Polymarket odds bar + three-way market warning

- Subscribe MANUAL_SIGNAL_MARKET_LOOKUP event
- Display odds % with color-coded PASS/CAUTION/BLOCK
- Show warning text when BLOCK or CAUTION
- Show orange banner when 3-way market detected
- All UI hidden until event received (no visual noise)"
```

---

## Phase 4 — F2: Live Bet Discovery

### Task 6: Tạo `LiveBetScanner`

**Files:**

- Create: `src/manual_signal/live_scanner.py`
- Create: `tests/manual_signal/test_live_scanner.py`

---

**Step 1: Viết failing tests**

Tạo `tests/manual_signal/test_live_scanner.py`:

```python
from __future__ import annotations

import pytest
from datetime import datetime, timezone, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

from src.manual_signal.live_scanner import LiveBetScanner
from src.events.schemas import MarketCandidateEvent


def _make_market(
    market_id: str = "mkt-1",
    question: str = "Will Chiefs beat Ravens?",
    sport: str = "nfl",
    outcome_prices: list[float] | None = None,
    outcomes: list[str] | None = None,
    created_hours_ago: float = 2.0,
    end_hours_from_now: float = 1.5,
    liquidity: float = 5000.0,
) -> MarketCandidateEvent:
    now = datetime.now(timezone.utc)
    prices = outcome_prices or [0.72, 0.28]
    teams = outcomes or ["Chiefs", "Ravens"]
    return MarketCandidateEvent(
        market_id=market_id,
        question=question,
        sport=sport,
        outcome_prices=prices,
        outcomes=teams,
        created_at=now - timedelta(hours=created_hours_ago),
        end_time=now + timedelta(hours=end_hours_from_now),
        liquidity=liquidity,
        volume=10000.0,
    )


# --- _is_binary_market ---

def test_is_binary_two_outcomes():
    scanner = LiveBetScanner(polymarket_client=MagicMock())
    market = _make_market(outcomes=["Chiefs", "Ravens"])
    assert scanner._is_binary_market(market) is True


def test_is_not_binary_three_outcomes():
    scanner = LiveBetScanner(polymarket_client=MagicMock())
    market = _make_market(outcomes=["Arsenal", "Draw", "Chelsea"])
    assert scanner._is_binary_market(market) is False


def test_is_not_binary_draw_in_question():
    scanner = LiveBetScanner(polymarket_client=MagicMock())
    market = _make_market(question="Will it end in a draw?", outcomes=["Yes", "No"])
    assert scanner._is_binary_market(market) is False


# --- _calculate_elapsed_pct ---

def test_elapsed_60_percent():
    scanner = LiveBetScanner(polymarket_client=MagicMock())
    # Market: started 6h ago, ends in 4h → total=10h, elapsed=6h → 60%
    market = _make_market(created_hours_ago=6.0, end_hours_from_now=4.0)
    pct = scanner._calculate_elapsed_pct(market)
    assert 0.58 <= pct <= 0.62


def test_elapsed_clamped_to_zero():
    scanner = LiveBetScanner(polymarket_client=MagicMock())
    # Market hasn't started yet (created in future — edge case)
    market = _make_market(created_hours_ago=-1.0, end_hours_from_now=5.0)
    pct = scanner._calculate_elapsed_pct(market)
    assert pct == 0.0


def test_elapsed_clamped_to_one():
    scanner = LiveBetScanner(polymarket_client=MagicMock())
    # Market already past end time
    market = _make_market(created_hours_ago=5.0, end_hours_from_now=-1.0)
    pct = scanner._calculate_elapsed_pct(market)
    assert pct == 1.0


# --- scan() ---

@pytest.mark.asyncio
async def test_scan_returns_binary_markets_above_threshold():
    mock_client = AsyncMock()
    # Market đã đi 70% (7h ago, ends in 3h) + leading_odds=0.72 → pass filter
    markets = [_make_market(created_hours_ago=7.0, end_hours_from_now=3.0, outcome_prices=[0.72, 0.28])]
    mock_client.fetch_sports_markets = AsyncMock(return_value=markets)

    scanner = LiveBetScanner(polymarket_client=mock_client)
    results = await scanner.scan(min_elapsed_pct=0.60, min_momentum=0.60)

    assert len(results) == 1
    assert results[0].leading_odds == pytest.approx(0.72)
    assert results[0].elapsed_pct >= 0.60


@pytest.mark.asyncio
async def test_scan_excludes_three_way_markets():
    mock_client = AsyncMock()
    markets = [
        _make_market(
            outcomes=["Arsenal", "Draw", "Chelsea"],
            outcome_prices=[0.40, 0.20, 0.40],
            created_hours_ago=7.0,
            end_hours_from_now=3.0,
        )
    ]
    mock_client.fetch_sports_markets = AsyncMock(return_value=markets)

    scanner = LiveBetScanner(polymarket_client=mock_client)
    results = await scanner.scan()

    assert results == []


@pytest.mark.asyncio
async def test_scan_results_sorted_by_leading_odds_desc():
    mock_client = AsyncMock()
    markets = [
        _make_market("mkt-1", outcome_prices=[0.65, 0.35], created_hours_ago=7.0, end_hours_from_now=3.0),
        _make_market("mkt-2", outcome_prices=[0.80, 0.20], created_hours_ago=7.0, end_hours_from_now=3.0),
        _make_market("mkt-3", outcome_prices=[0.70, 0.30], created_hours_ago=7.0, end_hours_from_now=3.0),
    ]
    mock_client.fetch_sports_markets = AsyncMock(return_value=markets)

    scanner = LiveBetScanner(polymarket_client=mock_client)
    results = await scanner.scan()

    assert results[0].leading_odds == pytest.approx(0.80)
    assert results[1].leading_odds == pytest.approx(0.70)
    assert results[2].leading_odds == pytest.approx(0.65)
```

**Step 2: Chạy để verify fail**

```bash
python -m pytest tests/manual_signal/test_live_scanner.py -v
```

---

**Step 3: Implement `src/manual_signal/live_scanner.py`**

```python
from __future__ import annotations

from datetime import datetime, timezone

import structlog

from src.events.schemas import MarketCandidateEvent
from src.ingestion.polymarket_client import PolymarketClient
from src.manual_signal.models import LiveBetCandidate

logger = structlog.get_logger()

_DRAW_KEYWORDS = frozenset(["draw", "tie", "hoa", "nem draw"])


class LiveBetScanner:
    """Scan Polymarket cho các kèo live binary đã đi 60%+ trận."""

    def __init__(self, polymarket_client: PolymarketClient) -> None:
        self._client = polymarket_client

    async def scan(
        self,
        min_elapsed_pct: float = 0.60,
        min_momentum: float = 0.60,
        max_results: int = 10,
    ) -> list[LiveBetCandidate]:
        try:
            markets = await self._client.fetch_sports_markets()
        except Exception as exc:
            logger.warning("live_scanner.fetch_failed", error=str(exc))
            return []

        candidates: list[LiveBetCandidate] = []
        for market in markets:
            if not self._is_binary_market(market):
                continue
            elapsed = self._calculate_elapsed_pct(market)
            if elapsed < min_elapsed_pct:
                continue
            if len(market.outcome_prices) < 2:
                continue
            home_odds = market.outcome_prices[0]
            away_odds = market.outcome_prices[1]
            leading_odds = max(home_odds, away_odds)
            if leading_odds < min_momentum:
                continue
            leading_team = market.outcomes[0] if home_odds >= away_odds else market.outcomes[1]
            home_team, away_team = self._parse_teams(market)
            candidates.append(LiveBetCandidate(
                market_id=market.market_id,
                question=market.question,
                home_team=home_team,
                away_team=away_team,
                sport=market.sport,
                home_odds=home_odds,
                away_odds=away_odds,
                leading_team=leading_team,
                leading_odds=leading_odds,
                elapsed_pct=elapsed,
                liquidity=market.liquidity,
            ))

        candidates.sort(key=lambda c: c.leading_odds, reverse=True)
        return candidates[:max_results]

    def _is_binary_market(self, market: MarketCandidateEvent) -> bool:
        if len(market.outcomes) != 2:
            return False
        question_lower = (market.question or "").lower()
        return not any(kw in question_lower for kw in _DRAW_KEYWORDS)

    def _calculate_elapsed_pct(self, market: MarketCandidateEvent) -> float:
        now = datetime.now(timezone.utc)
        created = market.created_at
        end = market.end_time
        if created is None or end is None or end <= created:
            return 0.0
        total = (end - created).total_seconds()
        elapsed = (now - created).total_seconds()
        return max(0.0, min(1.0, elapsed / total))

    def _parse_teams(self, market: MarketCandidateEvent) -> tuple[str, str]:
        if len(market.outcomes) >= 2:
            return market.outcomes[0], market.outcomes[1]
        return "Home", "Away"
```

**Step 4: Chạy tests**

```bash
python -m pytest tests/manual_signal/test_live_scanner.py -v
```

Expected: Tất cả PASS.

> **Note:** Nếu `MarketCandidateEvent` không có `outcomes`, `outcome_prices`, `created_at`, `end_time` attributes, đọc `src/events/schemas.py` và điều chỉnh field names cho đúng.

---

**Step 5: Commit**

```bash
git add src/manual_signal/live_scanner.py tests/manual_signal/test_live_scanner.py
git commit -m "feat(manual-signal): add LiveBetScanner

- Scans Polymarket for live binary markets with 60%+ elapsed time
- Filters: binary only (no draw keyword + exactly 2 outcomes)
- Momentum filter: leading_odds >= 0.60
- Results sorted by leading_odds desc (most confident first)
- Fail-safe: returns [] on any error (never breaks GUI)"
```

---

### Task 7: Thêm "Find Live Bets" Button + Live List vào GUI Panel

**Files:**

- Modify: `src/gui/panels/manual_signal.py`
- Test: `tests/gui/test_manual_signal_panel.py`

---

**Step 1: Viết failing test**

```python
# Thêm vào tests/gui/test_manual_signal_panel.py:

def test_panel_has_live_scan_method():
    from src.gui.panels.manual_signal import ManualSignalPanel
    assert hasattr(ManualSignalPanel, "_on_find_live_bets")
    assert hasattr(ManualSignalPanel, "_on_live_scan_result")


def test_panel_subscribes_live_scan_events():
    from src.gui.panels.manual_signal import ManualSignalPanel
    from src.gui.bus import AppEventBus
    from unittest.mock import MagicMock

    bus = AppEventBus()
    panel = ManualSignalPanel(bus=bus, runner=MagicMock(), proxy=MagicMock())
    assert "MANUAL_SIGNAL_LIVE_SCAN_RESULT" in bus._subscribers
```

**Step 2: Implement GUI changes trong `src/gui/panels/manual_signal.py`**

**2a. Thêm tag constants:**

```python
_TAG_LIVE_BETS_BTN = "manual_live_bets_btn"
_TAG_LIVE_BETS_SECTION = "manual_live_bets_section"
_TAG_LIVE_BETS_STATUS = "manual_live_bets_status"
_TAG_LIVE_BETS_LIST = "manual_live_bets_list"
```

**2b. Subscribe event:**

```python
bus.subscribe("MANUAL_SIGNAL_LIVE_SCAN_RESULT", self._on_live_scan_result)
```

**2c. Thêm UI** (trên input box trong `_build_ui`):

```python
# Live Bets Section — trước input box
with dpg.group():
    dpg.add_button(
        label="Find Live Bets",
        tag=_TAG_LIVE_BETS_BTN,
        callback=self._on_find_live_bets,
        width=150,
    )
    dpg.add_text("", tag=_TAG_LIVE_BETS_STATUS, color=(150, 150, 150))
    with dpg.group(tag=_TAG_LIVE_BETS_SECTION, show=False):
        dpg.add_text("Live Bets (click để phân tích):", color=(200, 200, 200))
        with dpg.group(tag=_TAG_LIVE_BETS_LIST):
            pass  # Rows sẽ được thêm động
```

**2d. Thêm handlers:**

```python
def _on_find_live_bets(self) -> None:
    """Trigger live scan trong background thread."""
    dpg.configure_item(_TAG_LIVE_BETS_BTN, enabled=False)
    dpg.set_value(_TAG_LIVE_BETS_STATUS, "Đang scan...")
    dpg.configure_item(_TAG_LIVE_BETS_SECTION, show=False)
    self._bus.publish("MANUAL_SIGNAL_LIVE_SCAN_STARTED", None)

    import threading
    threading.Thread(target=self._run_live_scan, daemon=True).start()

def _run_live_scan(self) -> None:
    """Chạy scan trong thread — publish result về bus."""
    import asyncio
    try:
        results = asyncio.run(self._scanner.scan())
        self._bus.publish("MANUAL_SIGNAL_LIVE_SCAN_RESULT", results)
    except Exception as exc:
        self._bus.publish("MANUAL_SIGNAL_LIVE_SCAN_RESULT", [])

def _on_live_scan_result(self, candidates: list) -> None:
    """Nhận kết quả scan, render danh sách."""
    dpg.configure_item(_TAG_LIVE_BETS_BTN, enabled=True)

    # Xóa rows cũ
    dpg.delete_item(_TAG_LIVE_BETS_LIST, children_only=True)

    if not candidates:
        dpg.set_value(_TAG_LIVE_BETS_STATUS, "Không tìm thấy kèo live phù hợp")
        return

    dpg.set_value(_TAG_LIVE_BETS_STATUS, f"Tìm được {len(candidates)} kèo live")
    dpg.configure_item(_TAG_LIVE_BETS_SECTION, show=True)

    for c in candidates:
        label = f"[{c.sport.upper()}] {c.home_team} vs {c.away_team}  |  {c.leading_team} {c.leading_odds:.0%}  ({c.elapsed_pct:.0%} elapsed)"
        match_input_text = f"{c.home_team} vs {c.away_team} / {c.sport}"
        dpg.add_button(
            label=label,
            parent=_TAG_LIVE_BETS_LIST,
            callback=lambda _, __, data=match_input_text: self._populate_input(data),
            width=-1,
        )

def _populate_input(self, match_text: str) -> None:
    """Điền tên kèo vào input box."""
    dpg.set_value("manual_input", match_text)  # Adjust tag name theo tag thực tế trong panel
```

> **Note:** Tìm tag name của input box trong `_build_ui` để thay `"manual_input"` cho đúng. Thường là tag được set khi `dpg.add_input_text(...)`.

**Step 3: Thêm `scanner` vào `__init__` của panel**

```python
def __init__(self, bus, runner, proxy, scanner=None):
    ...
    self._scanner = scanner  # LiveBetScanner instance
```

Và trong `src/gui/__main__.py`, khởi tạo scanner và truyền vào panel:

```python
from src.manual_signal.live_scanner import LiveBetScanner

live_scanner = LiveBetScanner(polymarket_client=polymarket_client_instance)
PANEL_REGISTRY["manual_signal"] = ManualSignalPanel(
    bus=bus,
    runner=manual_runner,
    proxy=control_proxy,
    scanner=live_scanner,  # NEW
)
```

**Step 4: Chạy tất cả tests**

```bash
python -m pytest tests/ -v --tb=short 2>&1 | tail -30
```

Expected: Tất cả PASS. Fix bất kỳ regression nào trước khi commit.

---

**Step 5: Commit**

```bash
git add src/gui/panels/manual_signal.py src/gui/__main__.py tests/gui/test_manual_signal_panel.py
git commit -m "feat(gui): add Find Live Bets button + live bet list

- 'Find Live Bets' button triggers LiveBetScanner in background thread
- Results displayed as clickable buttons — click auto-populates match input
- Shows sport, teams, leading odds%, elapsed% for each candidate
- No results message when scan finds nothing
- Button disabled during scan to prevent concurrent runs"
```

---

## Phase 5 — Integration Check

### Task 8: Tích hợp `PolymarketMarketLookup` vào `__main__.py`

**Files:**

- Modify: `src/gui/__main__.py`

---

**Step 1: Đọc `__main__.py` phần khởi tạo ManualSignalRunner (lines 587-619)**

```bash
sed -n '580,630p' src/gui/__main__.py
```

---

**Step 2: Thêm market_lookup vào runner instantiation**

Tìm đoạn tạo `manual_runner` và thêm:

```python
from src.manual_signal.market_lookup import PolymarketMarketLookup

market_lookup = PolymarketMarketLookup(timeout=10.0)

manual_runner = ManualSignalRunner(
    bus=bus,
    grok_client=shared_grok_client,
    gemini_client=shared_gemini_client,
    serp_client=shared_serp_client,
    iching_filter=iching_filter_instance,
    dynamo_reader=dynamo,
    martingale_repo=MartingaleRepository(...),
    market_lookup=market_lookup,  # NEW
)
```

---

**Step 3: Smoke test — chạy toàn bộ test suite**

```bash
python -m pytest tests/ -v --tb=short 2>&1 | grep -E "PASSED|FAILED|ERROR" | tail -20
```

Expected: 0 FAILED, 0 ERROR.

---

**Step 4: Final commit**

```bash
git add src/gui/__main__.py
git commit -m "feat: wire PolymarketMarketLookup into GUI main

- Inject market_lookup into ManualSignalRunner
- Inject LiveBetScanner into ManualSignalPanel
- Complete integration of all 4 win-rate improvement features"
```

---

## Checklist tổng kết

```
Phase 1 — Prompt Fix
[x] Task 1: _build_analysis_prompt binary-aware

Phase 2 — Market Lookup
[x] Task 2: MarketLookupResult + LiveBetCandidate models
[x] Task 3: PolymarketMarketLookup class + tests
[x] Task 4: Runner integration

Phase 3 — GUI Odds Display
[x] Task 5: Polymarket Odds Bar + Three-way warning

Phase 4 — Live Bet Discovery
[x] Task 6: LiveBetScanner class + tests
[x] Task 7: Find Live Bets button + live list GUI

Phase 5 — Integration
[x] Task 8: Wire everything in __main__.py
```

---

## Troubleshooting thường gặp

**Gamma API không có `?search=` param:**
→ Fallback: trong `PolymarketMarketLookup._search_markets()`, dùng `fetch_sports_markets()` của `PolymarketClient` rồi filter in-memory bằng `_score_market_match()`.

**`MarketCandidateEvent` không có `outcomes` / `outcome_prices` / `created_at` fields:**
→ Đọc `src/events/schemas.py` để xem field names thực tế. Điều chỉnh `LiveBetScanner` và tests cho đúng.

**DearPyGUI tag conflict khi thêm live bet rows:**
→ Dùng `dpg.generate_uuid()` làm tag cho dynamic buttons thay vì string tags.

**`asyncio.run()` trong thread gây conflict với existing event loop:**
→ Thay bằng `loop = asyncio.new_event_loop(); loop.run_until_complete(...)` trong `_run_live_scan`.
