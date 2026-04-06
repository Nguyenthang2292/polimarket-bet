# Manual Signal Win Rate Improvement — Design Document

**Date:** 2026-04-05
**Status:** Design Approved, Pending Implementation
**Goal:** Tăng win rate từ 50–60% lên 65–70%

---

## 1. Problem Statement

### Vấn đề gốc rễ: Correlated Error

Hệ thống hiện tại dùng 3 AI sources (Grok 60%, Gemini 20%, SerpAPI+Gemini 20%) với trọng số cố định. Cả 3 sources đều thực hiện cùng một hành động: **crawl web và dùng LLM reasoning**.

Khi tất cả đồng thuận mà vẫn sai, nguyên nhân là:
- Cả 3 đọc cùng nguồn thông tin → khi thông tin sai/thiếu, cả 3 sai theo
- Không có signal nào **thực sự độc lập** (market odds, sharp money)
- Prompt hardcode "football match" + "Draw" — sai cho Esport, NFL, Tennis

### Bối cảnh thực tế

- Sports mix: Esport, NFL, Tennis và các môn có binary outcome khác
- Thua phân bố đều, không lệch theo môn — vấn đề là **pipeline chất lượng tín hiệu**, không phải sport-specific
- I-Ching hiện dùng làm tham khảo, không phải hard gate

---

## 2. Scope của thiết kế này

| # | Feature | Mô tả ngắn |
|---|---------|------------|
| F1 | **Polymarket Odds Soft Filter** | Tìm market ID từ tên kèo, lấy odds, áp dụng soft threshold gate |
| F2 | **Live Bet Discovery** | Button "Find Live Bets" trong panel, scan kèo live binary với 60%+ elapsed + odds momentum |
| F3 | **Binary Market Detection** | Khi search market ID, detect và warn nếu là 3-way market |
| F4 | **Sport-agnostic Binary Prompts** | Prompt AI đúng cho bất kỳ binary sport nào, không hardcode "football" hay "Draw" |

**Non-goals:**
- Không tự động đặt cược
- Không thêm external sports data feed mới (ESPN, Sportradar, v.v.)
- Không thay đổi kiến trúc event bus / threading
- Không dynamic weight adjustment theo lịch sử (future work)

---

## 3. Design Approaches

### F1 + F3: Polymarket Market Lookup & Odds Integration

#### Approach A — Parallel Lookup + Soft Gate ✅ RECOMMENDED

Chạy market lookup **song song** với 3 AI sources trong cùng 90s window. Kết quả odds được áp dụng như một **soft gate** sau khi aggregation hoàn tất.

```
ManualSignalRunner
    ├── Task 1: GrokSignalSource        (60s timeout)
    ├── Task 2: GeminiSignalSource      (30s timeout)
    ├── Task 3: SerpSignalSource        (35s timeout)
    └── Task 4: PolymarketMarketLookup  (10s timeout)  ← NEW
         └── search Gamma API → find market → check binary → get odds
                ↓
    WeightedAggregator (AI sources only)
                ↓
    OddsFilter Gate:
        odds < 45%   → BLOCK
        odds 45–55%  → CAUTION
        odds > 55%   → PASS
```

**Pros:** Không làm chậm pipeline (parallel); odds là signal thực sự độc lập; hard-block khi market hoàn toàn trái chiều
**Cons:** Cần thêm Gamma API search endpoint; market matching có thể miss nếu tên kèo khác format

**Trade-off đã quyết định:** Soft threshold thay vì hard block ở 55% — tránh bỏ lỡ kèo AI phát hiện edge mà thị trường chưa price in.

#### Approach B — Sequential Lookup (không chọn)

Chạy lookup trước AI sources. Đơn giản hơn nhưng thêm 5–10s vào latency tổng thể. Không phù hợp vì pipeline đã có 90s timeout.

#### Approach C — Background Cache (không chọn)

Giữ cache markets refresh mỗi 5 phút. Quá phức tạp, YAGNI — search theo demand là đủ.

---

### F2: Live Bet Discovery

#### Approach A — Polymarket-only Scan với Elapsed% + Odds Threshold ✅ RECOMMENDED

Dùng Gamma API để fetch active sports markets, tính elapsed% từ `created_at` và `end_date_iso`, filter binary-only, hiển thị trong panel.

```
LiveBetScanner.scan()
    → fetch_sports_markets() (existing PolymarketClient)
    → filter: market_type == "binary"
    → filter: elapsed_pct >= 0.60
    → filter: abs(leading_odds - 0.50) >= 0.10  (có momentum)
    → sort by: leading_odds desc
    → return top N candidates
```

**Elapsed % formula:**
```
elapsed_pct = (now_utc - created_at) / (end_time - created_at)
```

**Odds momentum proxy** (không có historical data):
- `leading_odds = max(home_odds, away_odds)`
- Nếu `leading_odds > 0.60` → đang có momentum rõ ràng
- Kết hợp với `elapsed_pct >= 0.60` → kèo đã "ngã ngũ" một phần

**Pros:** Tận dụng hoàn toàn code hiện có; không cần external sports feed
**Cons:** Elapsed% estimation từ created_at không chính xác 100% (Polymarket tạo market trước event); momentum chỉ là proxy

#### Approach B — External Sports Feed (không chọn)

Kết nối ESPN/Sportradar API để lấy live match timeline. Chính xác hơn nhưng cần API key mới, phức tạp hơn, không phù hợp với YAGNI nguyên tắc hiện tại.

---

### F4: Sport-agnostic Binary Prompts

#### Approach A — Dynamic Prompt với is_binary flag ✅ RECOMMENDED

Thay `_build_analysis_prompt()` bằng version nhận `is_binary: bool` và `sport: str | None`. Loại bỏ "Draw" khi binary, loại bỏ hardcode "football match".

#### Approach B — Prompt template per sport (không chọn)

Tạo prompt riêng cho Esport/NFL/Tennis/v.v. Over-engineering — vấn đề cốt lõi là "Draw" và "football", không phải sport-specific knowledge.

---

## 4. Architecture — Các thành phần mới và thay đổi

### 4.1 New File: `src/manual_signal/market_lookup.py`

```python
@dataclass(slots=True)
class MarketLookupResult:
    market_id: str | None
    market_question: str | None
    market_type: Literal["binary", "three_way", "unknown"]
    home_odds: float | None       # implied probability for home/team_a
    away_odds: float | None       # implied probability for away/team_b
    odds_filter: Literal["PASS", "CAUTION", "BLOCK"]
    warning: str | None           # e.g. "3-way market detected"


class PolymarketMarketLookup:
    """Tìm Polymarket market tương ứng với một trận đấu và lấy odds."""

    async def lookup(self, match: MatchInput) -> MarketLookupResult:
        """
        1. Search Gamma API: GET /markets?search={home} {away}&active=true&closed=false
        2. Score kết quả bằng fuzzy match tên team trong market question
        3. Classify market type: binary (2 outcomes) vs three_way (3+ outcomes)
        4. Extract implied probability cho từng side từ outcomePrices
        5. Apply soft threshold:
               home_odds < 0.45  → BLOCK
               home_odds 0.45–0.55 → CAUTION
               home_odds > 0.55  → PASS
        """
        ...

    def _classify_market(self, market: dict) -> Literal["binary", "three_way", "unknown"]:
        """Đếm số outcome tokens. 2 → binary. 3+ → three_way."""
        ...

    def _apply_odds_filter(self, odds: float) -> Literal["PASS", "CAUTION", "BLOCK"]:
        if odds < 0.45:
            return "BLOCK"
        if odds < 0.55:
            return "CAUTION"
        return "PASS"
```

**Gamma API endpoint để dùng:**
```
GET https://gamma-api.polymarket.com/markets
    ?search={team_a}+{team_b}
    &active=true
    &closed=false
    &limit=10
```

---

### 4.2 New File: `src/manual_signal/live_scanner.py`

```python
@dataclass(slots=True)
class LiveBetCandidate:
    market_id: str
    question: str
    home_team: str          # parsed từ market question
    away_team: str
    sport: str
    home_odds: float        # implied probability
    away_odds: float
    leading_team: str       # team đang dẫn theo odds
    leading_odds: float     # odds của leading team
    elapsed_pct: float      # 0.0 – 1.0
    liquidity: float        # USDC


class LiveBetScanner:
    """Scan Polymarket cho các kèo live binary đã đi 60%+ trận."""

    async def scan(
        self,
        min_elapsed_pct: float = 0.60,
        min_momentum: float = 0.60,  # leading_odds phải > 0.60
        max_results: int = 10,
    ) -> list[LiveBetCandidate]:
        """
        1. fetch_sports_markets() từ existing PolymarketClient
        2. filter: market_type == "binary" (2 outcome tokens, không có "draw" trong question)
        3. filter: elapsed_pct >= min_elapsed_pct
        4. filter: leading_odds >= min_momentum
        5. sort by leading_odds desc (kèo chắc nhất lên đầu)
        6. return top max_results
        """
        ...

    def _calculate_elapsed_pct(self, market: MarketCandidateEvent) -> float:
        """
        elapsed = (now_utc - created_at) / (end_time - created_at)
        Clamp to [0.0, 1.0]
        """
        ...

    def _is_binary_market(self, market: MarketCandidateEvent) -> bool:
        """
        True nếu:
        - Chỉ có 2 outcomes (không phải 3+)
        - Question KHÔNG chứa: "draw", "tie", "hoa", "nem draw"
        """
        ...
```

---

### 4.3 Updated: `src/manual_signal/models.py`

Thêm fields vào `WinnerPrediction` và `ManualSignalReport`:

```python
@dataclass(slots=True)
class WinnerPrediction:
    recommended_team: str
    weighted_score: float
    sources: list[SourceResult]
    sources_agreement: str
    # NEW:
    polymarket_odds: float | None = None
    polymarket_odds_filter: Literal["PASS", "CAUTION", "BLOCK"] | None = None
    polymarket_market_type: Literal["binary", "three_way", "unknown"] | None = None
    polymarket_warning: str | None = None


@dataclass(slots=True)
class ManualSignalReport:
    match_input: MatchInput
    winner_prediction: WinnerPrediction
    iching_verdict: str
    iching_interpretation: str
    sizing_advice: ManualSizingAdvice
    generated_at: datetime
    errors: list[str] = field(default_factory=list)
    # NEW:
    market_lookup: MarketLookupResult | None = None
```

---

### 4.4 Updated: `src/manual_signal/runner.py`

**Thêm Task 4 — Market Lookup (parallel với AI sources):**

```python
# Trong _run_pipeline():
lookup_task = asyncio.create_task(
    self._market_lookup.lookup(match_input),
    name="market_lookup"
)

# Chạy parallel với 3 AI sources, nhưng KHÔNG block nếu lookup fail
done, pending = await asyncio.wait(
    [grok_task, gemini_task, serp_task, lookup_task],
    timeout=90.0,
    return_when=asyncio.ALL_COMPLETED,
)

# Lấy kết quả lookup (optional - không block pipeline nếu fail)
lookup_result: MarketLookupResult | None = None
if lookup_task in done and not lookup_task.exception():
    lookup_result = lookup_task.result()
    bus.publish(MANUAL_SIGNAL_MARKET_LOOKUP, lookup_result)

# Annotate WinnerPrediction với Polymarket data
if lookup_result:
    winner_prediction.polymarket_odds = lookup_result.home_odds
    winner_prediction.polymarket_odds_filter = lookup_result.odds_filter
    winner_prediction.polymarket_market_type = lookup_result.market_type
    winner_prediction.polymarket_warning = lookup_result.warning
```

---

### 4.5 Updated: `src/manual_signal/sources.py`

**Thay `_build_analysis_prompt()`:**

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
            "IMPORTANT: This is a BINARY outcome match — "
            f"either {match.home_team} wins or {match.away_team} wins. "
            "There is NO draw/tie possibility."
        )
    else:
        winner_options = f'"{match.home_team}", "{match.away_team}", or "Draw"'
        outcome_note = "This match may end in a draw."

    return (
        "IMPORTANT: You MUST reply using EXACTLY this format:\n\n"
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

---

### 4.6 Updated: `src/gui/panels/manual_signal.py`

**Thêm 3 UI elements:**

#### A. Polymarket Odds Bar (sau I-Ching section)

```
┌─ Polymarket Market ──────────────────────────────┐
│ Market: "Team A vs Team B - NFL Week 12"          │
│ Odds: [████████░░] 72%  →  ✅ PASS               │
│ [CAUTION: Odds 48% — market có xu hướng ngược]   │  ← chỉ show nếu CAUTION/BLOCK
└──────────────────────────────────────────────────┘
```

Color coding:
- PASS: green text
- CAUTION: yellow text + warning message
- BLOCK: red text + warning message
- market_type == "three_way": orange banner "⚠️ Market này có kết quả Hoà — kèo 3 chiều"

#### B. Live Bets Section (inline, collapsible)

```
┌─ [🔴 Find Live Bets]  ──────────────────────────┐
│  ← button bấm để trigger scan                   │
│                                                  │
│  [Khi scan xong, hiện danh sách:]               │
│  ┌──────────────────────────────────────────┐   │
│  │ NFL  │ Chiefs vs Ravens  │ Chiefs 74%  ↑ │   │  ← click → populate input
│  │ Tennis│ Djokovic vs Alcaraz│ Djok 68%  ↑ │   │
│  │ Esport│ T1 vs G2          │ T1 71%      │   │
│  └──────────────────────────────────────────┘   │
└──────────────────────────────────────────────────┘
```

- Mỗi row là button clickable → tự điền input box "Team A vs Team B / League"
- Refresh button để scan lại
- Hiện elapsed% và liquidity làm tooltip hoặc sub-text

#### C. Three-way Market Warning Banner

```
⚠️  Market này bao gồm kết quả "Hoà" — đây là kèo 3 chiều.
    Hệ thống được tối ưu cho kèo 2 chiều. Kết quả có thể kém chính xác hơn.
```

Hiện dưới input field khi `market_type == "three_way"`.

---

### 4.7 New Event Types

Thêm vào constants hoặc dùng inline strings (theo pattern hiện tại):

```python
MANUAL_SIGNAL_MARKET_LOOKUP = "MANUAL_SIGNAL_MARKET_LOOKUP"
# payload: MarketLookupResult

MANUAL_SIGNAL_LIVE_SCAN_STARTED = "MANUAL_SIGNAL_LIVE_SCAN_STARTED"
# payload: None

MANUAL_SIGNAL_LIVE_SCAN_RESULT = "MANUAL_SIGNAL_LIVE_SCAN_RESULT"
# payload: list[LiveBetCandidate]
```

---

## 5. Data Flow Diagram

```
User types "Chiefs vs Ravens / NFL"
            │
            ▼
    ManualSignalRunner.run_in_thread()
            │
    ┌───────┴────────────────────────────────┐
    │                                         │
    ▼                                         ▼
AI Sources (parallel, 90s)         PolymarketMarketLookup (10s)
    │                                         │
    │  GrokSource    → SourceResult           │  search Gamma API
    │  GeminiSource  → SourceResult           │  → find "Chiefs vs Ravens" market
    │  SerpSource    → SourceResult           │  → classify: binary ✓
    │                                         │  → home_odds: 0.72
    └─────────┬───────────────────────────────┘
              │
              ▼
    WeightedAggregator
    (AI sources only, 60/20/20)
              │
              ▼
    WinnerPrediction + annotate Polymarket odds
              │
    ┌─────────┴──────────────────────────────┐
    │ odds_filter = PASS (0.72 > 0.55)        │
    │ recommendation: Chiefs                  │
    └─────────┬──────────────────────────────┘
              │
              ▼
    I-Ching Filter → verdict
              │
              ▼
    GeminiSizingAdvisor → stake recommendation
              │
              ▼
    publish MANUAL_SIGNAL_COMPLETE
              │
              ▼
    GUI renders: odds bar ✅ PASS, conclusion, sizing
```

---

## 6. Implementation Plan

### Phase 1 — Core Signal Quality (F4) — Không cần API mới
- [ ] Update `_build_analysis_prompt()` trong `sources.py` → binary-aware, remove "football" hardcode
- [ ] Add `is_binary: bool = True` parameter, default True (safe default vì user muốn loại 3-way)
- [ ] Test với Esport và NFL input

### Phase 2 — Market Lookup (F1 + F3)
- [ ] Tạo `src/manual_signal/market_lookup.py` với `PolymarketMarketLookup`
- [ ] Implement Gamma API search: `GET /markets?search={team_a}+{team_b}`
- [ ] Implement `_classify_market()` — count outcome tokens
- [ ] Implement `_apply_odds_filter()` — soft threshold 45/55
- [ ] Add `MarketLookupResult` dataclass vào `models.py`
- [ ] Update `runner.py` — Task 4 parallel lookup
- [ ] Publish `MANUAL_SIGNAL_MARKET_LOOKUP` event
- [ ] Update `WinnerPrediction` model với polymarket fields

### Phase 3 — GUI Updates (F1 + F3 display)
- [ ] Thêm Polymarket Odds Bar section vào `manual_signal.py` panel
- [ ] Subscribe `MANUAL_SIGNAL_MARKET_LOOKUP` event
- [ ] Color-coded PASS/CAUTION/BLOCK display
- [ ] Three-way market warning banner

### Phase 4 — Live Bet Discovery (F2)
- [ ] Tạo `src/manual_signal/live_scanner.py` với `LiveBetScanner`
- [ ] Implement `_calculate_elapsed_pct()` từ `created_at` + `end_date`
- [ ] Implement `_is_binary_market()` — 2 outcomes + no "draw" in question
- [ ] Implement `scan()` — filter, sort, return top N
- [ ] Thêm "Find Live Bets" button vào GUI panel
- [ ] Implement collapsible LiveBets section với clickable rows
- [ ] Subscribe `MANUAL_SIGNAL_LIVE_SCAN_RESULT` event
- [ ] Auto-populate input khi click row

---

## 7. Decision Log

| # | Quyết định | Alternatives considered | Lý do chọn |
|---|-----------|------------------------|------------|
| D1 | Polymarket odds là **soft gate** (không phải weighted source thứ 4) | Weighted source A, Hard block B | A: 3 AI sources vẫn chiếm 70-80%, không đủ override. B: Quá rigid, bỏ lỡ edge cases. Soft gate cho phép signal độc lập mà không override hoàn toàn |
| D2 | Soft threshold: **45% BLOCK, 45-55% CAUTION, 55%+ PASS** | 50/50 hard split | Tránh bỏ lỡ kèo có odds 52-55% nơi AI có thể đúng; 45% là mức thị trường đã nghiêng rõ ràng |
| D3 | Live Bet Discovery dùng **Polymarket-only** (không external sports feed) | ESPN/Sportradar API | YAGNI — external feed cần API key mới, maintenance overhead; elapsed% từ Gamma API đủ dùng cho MVP |
| D4 | Binary filter áp dụng ở **F2 (Live Discovery) + F3 (Market Search)**, không toàn bộ system | Áp dụng toàn bộ | User chỉ yêu cầu B — cảnh báo khi search market 3-way, không block manual input |
| D5 | Prompt default `is_binary=True` | Detect từ market lookup | Safe default: user đã nói muốn loại kèo hoà; nếu lookup fail, vẫn dùng binary prompt |
| D6 | Market lookup chạy **parallel** (không blocking) | Sequential trước AI sources | Không tăng latency tổng thể; nếu lookup fail thì pipeline vẫn chạy bình thường |

---

## 8. Risk & Assumptions

### Assumptions
- Gamma API hỗ trợ `?search=` query parameter cho `/markets` endpoint
- Polymarket markets cho Esport/NFL/Tennis có tên team trong market question theo format nhận ra được
- `created_at` và `end_date_iso` có sẵn trong market payload (đã thấy trong `_parse_market()`)
- Elapsed% từ market lifecycle là proxy đủ tốt khi không có external sports feed

### Risks & Mitigations

| Risk | Xác suất | Mitigation |
|------|----------|------------|
| Gamma API không có `?search=` | Thấp | Fallback: fetch all markets + fuzzy search in-memory |
| Market name format không match tên kèo user nhập | Trung bình | Fuzzy matching với threshold 0.5; show "not found" gracefully thay vì block |
| Elapsed% sai cho events tạo market sớm (pre-event) | Trung bình | Chỉ show kèo có `leading_odds > 0.60` AND `elapsed > 0.60` — double filter giảm false positives |
| Lookup timeout gây chậm pipeline | Thấp | 10s timeout, chạy parallel — không block 90s AI window |

---

## 9. Success Metrics

| Metric | Baseline | Target |
|--------|----------|--------|
| Win rate (paper trading) | 50–60% | 65–70% |
| BLOCK rate (Polymarket filter) | N/A | < 30% (nếu cao hơn, re-calibrate threshold) |
| Live scan avg results per run | N/A | 3–8 candidates |
| Pipeline latency (P90) | ~90s | ≤ 95s (lookup overhead ≤ 5s) |
