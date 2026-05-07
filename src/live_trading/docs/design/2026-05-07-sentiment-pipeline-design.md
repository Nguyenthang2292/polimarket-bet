# Design: Sentiment Research Pipeline (Step 2 Parallel)

**Date**: 2026-05-07  
**Status**: Design — pending implementation  
**Author**: Brainstorming session

---

## 1. Context & Goal

Pipeline LLM hiện tại (`EnrichmentService` → `DataGatherer` + `DualSignalExtractor`) dùng Grok/Gemini
để generate `predicted_yes_probability`. Hệ thống này bị giới hạn bởi:

- Circuit breaker Grok/Gemini khi provider down
- Scan interval dài (5-10 phút/cycle) do LLM latency
- Không có real-time social sentiment

**Mục tiêu**: Thêm 1 pipeline song song scrape trực tiếp Twitter + Reddit + RSS, dùng
Amazon Comprehend + Gemini để tính `predicted_yes_probability` độc lập. Khi cả 2 pipeline
cùng fire trên 1 market, chọn signal có `confidence_score` cao hơn.

---

## 2. Understanding Lock (Confirmed)

- **What**: `SentimentEnrichmentService` — parallel service, cùng interface với `EnrichmentService`
- **Why**: Tăng cơ hội signal, fallback khi LLM pipeline down
- **Sources**: Twitter (Playwright/WebSessionManager), Reddit (official API), RSS (ESPN/BBC/Sky/TheScore)
- **NLP**: Amazon Comprehend (fast pass) → Gemini API (probability number)
- **Integration**: Parallel signal → dedup by `confidence_score` → `DecisionEngine` (EV gate → Bayesian → Kelly)
- **Non-goal**: Không thay thế Grok/Gemini pipeline, không merge thành 1 pipeline

---

## 3. Architecture Overview

```
headless.py main()
├── _build_enrichment_service()          # Existing — Grok + Gemini
└── _build_sentiment_service()           # NEW — Twitter + Reddit + RSS

runtime.run_cycle() per market:
├── asyncio.gather(
│     enrichment_service.enrich_only(market),    # LLM signal
│     sentiment_service.enrich_only(market),     # Sentiment signal
│   )
├── _dedup_signals(llm_signal, sentiment_signal) → winner (higher confidence)
└── DecisionEngine.decide(candidate, winner_signal, ...)
      ├── EV gate
      ├── Longshot gate
      ├── ScoringEngine (edge + confidence)
      ├── BayesianUpdater
      ├── Kelly sizing
      └── TradeExecutor → CLOB API
```

---

## 4. New Module: `src/sentiment/`

```
src/sentiment/
├── __init__.py
├── protocols.py                      # TwitterLike, RedditLike, RSSLike protocols
├── twitter_web_client.py             # Playwright — mirrors GrokWebClient
├── reddit_api_client.py              # Official Reddit API (read-only)
├── rss_feed_client.py                # Sports RSS feeds parser
├── comprehend_client.py              # AWS Comprehend wrapper
├── sentiment_signal_extractor.py    # Comprehend → Gemini → predicted_yes_probability
├── sentiment_data_gatherer.py       # Orchestrates 3 sources → raw text
└── sentiment_enrichment_service.py  # Mirrors EnrichmentService.enrich_only() interface
```

---

## 5. Component Design

### 5.1 `twitter_web_client.py`

Mirror hoàn toàn pattern của `GrokWebClient` + `WebSessionManager`.

```python
class TwitterWebClient:
    def __init__(
        self,
        session_manager: WebSessionManager,
        response_timeout_sec: float = 30.0,
        max_tweets: int = 20,
    ) -> None: ...

    async def search_tweets(
        self,
        query: str,
        max_results: int = 20,
    ) -> list[str]:  # raw tweet texts
        """Search twitter.com/search?q={query}&f=live via Playwright session."""
        ...
```

**Config env vars** (mirror Grok pattern):

```
TWITTER_PROFILE_DIR=browser-profiles/twitter
TWITTER_COOKIE_PATH=.cookies/twitter.json
USE_HEADLESS_TWITTER=true
TWITTER_SEARCH_TIMEOUT_SEC=30
```

**Session management**: Dùng lại `WebSessionManager` với `provider="twitter"`, `base_url="https://twitter.com"`.

**Cookie path**: `.cookies/twitter.json` — operator login thủ công 1 lần qua noVNC như Grok/Gemini.

---

### 5.2 `reddit_api_client.py`

Dùng Reddit JSON API (không cần auth, read-only):

```python
class RedditAPIClient:
    BASE_URL = "https://www.reddit.com"
    SUBREDDITS = ["PredictIt", "Sportsbook", "sportsball", "sports"]

    def __init__(
        self,
        timeout: float = 10.0,
        max_posts: int = 20,
        user_agent: str = "polymarket-sentiment-bot/1.0",
    ) -> None: ...

    async def search_posts(
        self,
        query: str,
        max_results: int = 20,
    ) -> list[str]:  # raw post titles + bodies
        """GET /r/{sub}/search.json?q={query}&sort=new&limit=25"""
        ...
```

**Endpoint**: `https://www.reddit.com/search.json?q={query}&sort=new&limit=25&type=link`

**Rate limit**: 60 req/min unauthenticated. `ProviderCircuitBreaker` sẽ handle 429s.

---

### 5.3 `rss_feed_client.py`

Static list sports RSS feeds, parse qua `feedparser`:

```python
SPORTS_RSS_FEEDS = [
    "https://www.espn.com/espn/rss/news",
    "https://feeds.bbci.co.uk/sport/rss.xml",
    "https://www.skysports.com/rss/12040",   # Sky Sports News
    "https://www.thescore.com/rss/news.xml",
]

class RSSFeedClient:
    def __init__(
        self,
        feeds: list[str] = SPORTS_RSS_FEEDS,
        max_items_per_feed: int = 10,
        timeout: float = 5.0,
        max_age_hours: float = 6.0,   # bỏ qua items > 6 giờ tuổi
    ) -> None: ...

    async def search_items(
        self,
        query: str,
        max_results: int = 15,
    ) -> list[str]:
        """Fetch all feeds, filter items có title/summary chứa query keywords."""
        ...
```

**Dependency**: `feedparser` (pure Python, no extra auth).

**Freshness filter**: Bỏ qua RSS items cũ hơn `max_age_hours` — sports news cũ > 6h không còn relevant với market đang active.

---

### 5.4 `comprehend_client.py`

Wrapper boto3 cho Amazon Comprehend:

```python
class ComprehendClient:
    def __init__(
        self,
        region: str = "us-east-1",
        language_code: str = "en",
        batch_size: int = 25,       # Comprehend max batch = 25 docs
    ) -> None:
        self._client = boto3.client("comprehend", region_name=region)

    def analyze_sentiment_batch(
        self,
        texts: list[str],
    ) -> list[SentimentResult]:
        """
        Returns per-text:
          - sentiment: POSITIVE | NEGATIVE | NEUTRAL | MIXED
          - scores: {Positive: float, Negative: float, Neutral: float, Mixed: float}
        """
        ...

    def aggregate(
        self,
        results: list[SentimentResult],
        market_side: str,   # "YES" | "NO" — để map sentiment → probability
    ) -> AggregatedSentiment:
        """
        Tính:
          - bullish_ratio: tỉ lệ POSITIVE results
          - avg_positive_score: trung bình Positive confidence
          - avg_negative_score
          - preliminary_probability: bullish_ratio * avg_positive_score (raw, chưa calibrate)
        """
        ...
```

**IAM**: EC2 instance role cần `comprehend:DetectSentimentBatch` permission.

**Cost**: ~$0.0001/100 chars. 20 tweets × ~200 chars = ~0.4 cents/market scan.

---

### 5.5 `sentiment_signal_extractor.py`

Comprehend output → Gemini → `predicted_yes_probability` (số thực).

```python
class SentimentSignalExtractor:
    def __init__(
        self,
        comprehend_client: ComprehendClient,
        gemini_client: GeminiLike,
        provider_circuit: ProviderCircuitBreaker | None = None,
    ) -> None: ...

    async def extract(
        self,
        market_question: str,
        implied_prob_yes: float,
        raw_texts: list[str],          # từ Twitter + Reddit + RSS
    ) -> SentimentSignalResult:
        """
        1. Comprehend.analyze_sentiment_batch(raw_texts)
        2. aggregate() → bullish_ratio, preliminary_probability
        3. Gemini prompt với context → predicted_yes_probability (float)
        4. Return SentimentSignalResult
        """
        ...
```

**Gemini Prompt Template**:

```
Market: "{market_question}"
Current market implied probability (YES): {implied_prob_yes:.2%}

Social media sentiment analysis ({n_texts} sources):
- Bullish ratio: {bullish_ratio:.1%}
- Avg positive confidence: {avg_positive:.2f}
- Avg negative confidence: {avg_negative:.2f}

Top relevant snippets:
{top_3_snippets}

Based ONLY on this social sentiment data, estimate the TRUE probability this market 
resolves YES. Consider that strong sentiment often leads the market by 1-6 hours.

Respond with JSON only:
{{"predicted_yes_probability": 0.XX, "confidence": 0.XX, "reasoning": "..."}}
```

**Output struct**:

```python
@dataclass
class SentimentSignalResult:
    predicted_yes_probability: float | None
    confidence_score: float | None          # Gemini's self-reported confidence
    bullish_ratio: float                    # từ Comprehend aggregate
    source_count: int                       # số snippets tìm được
    enrichment_status: str                  # "success" | "failed" | "degraded"
    fallback_used: bool
```

---

### 5.6 `sentiment_data_gatherer.py`

Orchestrate 3 sources, return raw texts cho extractor:

```python
class SentimentDataGatherer:
    def __init__(
        self,
        twitter_client: TwitterWebClient | None,
        reddit_client: RedditAPIClient,
        rss_client: RSSFeedClient,
        max_texts_total: int = 40,       # cap tổng để không spam Comprehend
        provider_circuit: ProviderCircuitBreaker | None = None,
    ) -> None: ...

    async def gather(
        self,
        market_question: str,
        search_keywords: list[str],      # extracted từ market_question
    ) -> list[str]:
        """
        asyncio.gather(
            twitter_client.search_tweets(query),   # optional, có thể None
            reddit_client.search_posts(query),
            rss_client.search_items(query),
        )
        Merge + dedup + truncate → max_texts_total items
        """
        ...
```

**Keyword extraction**: Dùng regex/simple NLP để extract proper nouns từ `market_question`.
Ví dụ: `"Will Manchester United win the Premier League?"` → `["Manchester United", "Premier League"]`.

---

### 5.7 `sentiment_enrichment_service.py`

Mirror interface của `EnrichmentService.enrich_only()`:

```python
class SentimentEnrichmentService:
    def __init__(
        self,
        data_gatherer: SentimentDataGatherer,
        extractor: SentimentSignalExtractor,
        provider_circuit: ProviderCircuitBreaker | None = None,
        signal_cache_ttl_sec: float = 300.0,
    ) -> None: ...

    async def astart(self) -> None:
        """Start browser sessions nếu có TwitterWebClient."""
        ...

    async def aclose(self) -> None:
        """Close browser sessions."""
        ...

    async def enrich_only(
        self,
        event: MarketCandidateEvent,
    ) -> EnrichedSignalEvent:
        """
        1. _extract_keywords(event.question)
        2. data_gatherer.gather(question, keywords)
        3. extractor.extract(question, implied_prob, raw_texts)
        4. Map SentimentSignalResult → EnrichedSignalEvent
        5. Set signal_source="sentiment" (new field for logging)
        """
        ...
```

**Output mapping** `SentimentSignalResult` → `EnrichedSignalEvent`:

| EnrichedSignalEvent field | Source |
|--------------------------|--------|
| `predicted_yes_probability` | Gemini output |
| `confidence_score` | Gemini self-reported confidence |
| `agreement_ratio` | `bullish_ratio` từ Comprehend |
| `source_quality` | `min(source_count / 20, 1.0)` — normalize 0-1 |
| `enrichment_status` | "success" / "failed" / "degraded" |
| `fallback_used` | True nếu Twitter down, chỉ dùng Reddit + RSS |

---

## 6. Dedup Logic

Thêm helper function vào `src/live_trading/runtime.py`:

```python
def _dedup_signals(
    llm_signal: EnrichedSignalEvent | None,
    sentiment_signal: EnrichedSignalEvent | None,
) -> tuple[EnrichedSignalEvent | None, str]:
    """
    Returns: (winner_signal, source_label)
    source_label: "llm" | "sentiment" | "none"
    """
    if llm_signal is None and sentiment_signal is None:
        return None, "none"
    if llm_signal is None or llm_signal.enrichment_status != "success":
        return sentiment_signal, "sentiment"
    if sentiment_signal is None or sentiment_signal.enrichment_status != "success":
        return llm_signal, "llm"

    llm_conf = float(llm_signal.confidence_score or 0.0)
    sent_conf = float(sentiment_signal.confidence_score or 0.0)

    if llm_conf >= sent_conf:
        return llm_signal, "llm"
    return sentiment_signal, "sentiment"
```

**Trong `run_cycle()`**:

```python
# Concurrent enrichment
llm_signal, sentiment_signal = await asyncio.gather(
    enrichment_service.enrich_only(market),
    sentiment_service.enrich_only(market) if sentiment_service else _null_signal(market),
    return_exceptions=True,
)

# Dedup
winner_signal, signal_source = _dedup_signals(
    llm_signal if not isinstance(llm_signal, Exception) else None,
    sentiment_signal if not isinstance(sentiment_signal, Exception) else None,
)

if winner_signal is None:
    continue

# Log which source won
logger.info("live.signal_source_selected", market_id=market.market_id, source=signal_source)

# Proceed to DecisionEngine as before
decision = engine.decide(market, winner_signal, profile, sizing_mode)
```

---

## 7. Integration: `headless.py`

### `_build_sentiment_service()`

```python
def _build_sentiment_service() -> SentimentEnrichmentService | None:
    if not _str_flag("SENTIMENT_PIPELINE_ENABLED", False):
        return None

    from src.sentiment.twitter_web_client import TwitterWebClient
    from src.sentiment.reddit_api_client import RedditAPIClient
    from src.sentiment.rss_feed_client import RSSFeedClient
    from src.sentiment.comprehend_client import ComprehendClient
    from src.sentiment.sentiment_signal_extractor import SentimentSignalExtractor
    from src.sentiment.sentiment_data_gatherer import SentimentDataGatherer
    from src.sentiment.sentiment_enrichment_service import SentimentEnrichmentService

    twitter_client = None
    if _str_flag("USE_HEADLESS_TWITTER", False):
        twitter_session = WebSessionManager(
            provider="twitter",
            cookie_path=_resolve_cookie_path("twitter"),
            profile_dir=_resolve_profile_dir("twitter"),
            base_url="https://twitter.com",
            headless=_resolve_web_client_headless(),
            stealth=True,
            conv_cleanup_every_n=_int_env("CONV_CLEANUP_EVERY_N", 20),
            conv_keep_last_n=_int_env("CONV_KEEP_LAST_N", 3),
        )
        twitter_client = TwitterWebClient(session_manager=twitter_session)

    comprehend = ComprehendClient(
        region=str(os.getenv("AWS_REGION", "us-east-1")),
    )
    gemini_key_string = _resolve_gemini_key_string()
    gemini_client = (
        RotatingGeminiClient.from_key_string(gemini_key_string, model=str(settings.gemini_text_model))
        if "," in gemini_key_string
        else GeminiTextClient(api_key=gemini_key_string, model=str(settings.gemini_text_model))
    )
    extractor = SentimentSignalExtractor(
        comprehend_client=comprehend,
        gemini_client=gemini_client,
    )
    gatherer = SentimentDataGatherer(
        twitter_client=twitter_client,
        reddit_client=RedditAPIClient(),
        rss_client=RSSFeedClient(),
    )
    return SentimentEnrichmentService(
        data_gatherer=gatherer,
        extractor=extractor,
    )
```

### Env Vars mới

```bash
SENTIMENT_PIPELINE_ENABLED=true       # master toggle, default false
USE_HEADLESS_TWITTER=true              # bật Twitter scraping
TWITTER_PROFILE_DIR=browser-profiles/twitter
TWITTER_COOKIE_PATH=.cookies/twitter.json
TWITTER_SEARCH_TIMEOUT_SEC=30
```

---

## 8. `ProviderCircuitBreaker` Extension

Thêm 3 providers mới vào circuit breaker config:

```python
SENTIMENT_PROVIDERS: tuple[str, ...] = ("twitter", "reddit", "comprehend")
```

- **twitter**: Trip khi browser session expired / 429 liên tục
- **reddit**: Trip khi 429 từ Reddit API  
- **comprehend**: Trip khi AWS Comprehend error (throttle / service unavailable)

`SentimentEnrichmentService` inject cùng `ProviderCircuitBreaker` instance như `EnrichmentService` (hoặc instance riêng tùy preference).

---

## 9. Data Flow Diagram

```
[Twitter]──(Playwright)──┐
[Reddit] ──(JSON API) ───┤──SentimentDataGatherer──raw_texts──┐
[RSS]    ──(feedparser)──┘                                     │
                                                               ▼
                                               ComprehendClient.analyze_batch()
                                                               │
                                               AggregatedSentiment (bullish_ratio, scores)
                                                               │
                                               GeminiClient.generate(prompt + context)
                                                               │
                                               predicted_yes_probability (float)
                                                               │
                                      SentimentEnrichmentService.enrich_only()
                                                               │
                                               EnrichedSignalEvent
                                                               │
                              ┌────────────────────────────────┘
                              │  _dedup_signals(llm_signal, sentiment_signal)
                              │     → pick higher confidence_score
                              │
                              ▼
                         DecisionEngine
                         ├── EV gate
                         ├── Longshot gate  
                         ├── ScoringEngine (edge + confidence)
                         ├── BayesianUpdater
                         ├── RiskGate (kelly sizing)
                         └── TradeExecutor → Polymarket CLOB API
```

---

## 10. Error Handling

| Scenario | Behavior |
|----------|----------|
| Twitter session expired | `enrichment_status="degraded"`, fallback Reddit+RSS only |
| Reddit 429 | Circuit breaker trips, `source_quality` reduced |
| Comprehend unavailable | `enrichment_status="failed"`, sentiment signal = None |
| Gemini timeout | `enrichment_status="failed"`, sentiment signal = None |
| 0 texts found (no relevant content) | `enrichment_status="failed"` — không trade |
| LLM pipeline AND sentiment both fail | `DecisionEngine` skips market (no signal) |

---

## 11. Testing Strategy

- `SentimentDataGatherer`: Mock Twitter/Reddit/RSS clients, assert keyword extraction + merge logic
- `ComprehendClient`: Mock boto3 `detect_sentiment_batch` response
- `SentimentSignalExtractor`: Mock Comprehend + Gemini, assert probability mapping
- `SentimentEnrichmentService`: Integration test với mock gatherer + extractor
- `_dedup_signals()`: Unit test tất cả edge cases (both None, one fails, tie)

---

## 12. Decision Log

| Decision | Alternatives | Rationale |
|----------|-------------|-----------|
| Parallel service, không inject vào DataGatherer | Inject vào DataGatherer hiện tại | Tách biệt circuit breaker, không làm hỏng LLM pipeline |
| Chọn signal theo `confidence_score` cao hơn | Weighted average cả 2 | YAGNI — đơn giản, deterministic, dễ debug |
| Amazon Comprehend cho NLP fast pass | Local FinBERT model | Zero deployment, IAM-native với EC2, pay-per-use |
| Gemini output probability number trực tiếp | Gemini chỉ classify sentiment | Cần số thực cho EV gate / Bayesian — không dùng mapping thủ công |
| Twitter qua Playwright/WebSessionManager | Twitter API paid | Tái dùng infrastructure có sẵn, không tốn thêm chi phí |
| Reddit official JSON API | Playwright | Reddit API stable, free, không cần browser overhead |
| RSS static list trong code | Dynamic từ config | YAGNI — sports feed list không thay đổi thường xuyên |
| `SENTIMENT_PIPELINE_ENABLED=false` mặc định | Bật mặc định | Safe rollout — operator bật tường minh sau khi test |

---

## 13. Files Cần Tạo / Sửa

### Tạo mới

```
src/sentiment/__init__.py
src/sentiment/protocols.py
src/sentiment/twitter_web_client.py
src/sentiment/reddit_api_client.py
src/sentiment/rss_feed_client.py
src/sentiment/comprehend_client.py
src/sentiment/sentiment_signal_extractor.py
src/sentiment/sentiment_data_gatherer.py
src/sentiment/sentiment_enrichment_service.py
```

### Sửa

```
src/live_trading/headless.py       — thêm _build_sentiment_service(), wire vào main()
src/live_trading/runtime.py        — thêm sentiment_service param, dedup trong run_cycle()
src/enrichment/provider_breaker_instances.py  — thêm twitter/reddit/comprehend providers
.env.example                       — thêm SENTIMENT_PIPELINE_ENABLED, USE_HEADLESS_TWITTER
```

### Dependencies mới

```
feedparser          # RSS parsing
boto3               # đã có (DynamoDB) — chỉ cần thêm Comprehend permission
```

---

## 14. Rollout Plan

1. **Phase 1**: Deploy với `SENTIMENT_PIPELINE_ENABLED=false` — code có nhưng không chạy
2. **Phase 2**: Bật `SENTIMENT_PIPELINE_ENABLED=true`, `USE_HEADLESS_TWITTER=false` — chỉ Reddit + RSS + Comprehend + Gemini (không cần Twitter session)
3. **Phase 3**: Login Twitter qua noVNC, bật `USE_HEADLESS_TWITTER=true`
4. **Monitor**: Log `signal_source_selected` để track tỉ lệ LLM vs sentiment wins

---

## 15. Open Items (cần quyết định trước implement)

- [ ] Confirm IAM role EC2 có `comprehend:DetectSentimentBatch` permission
- [ ] Confirm Gemini key dùng cho sentiment pipeline — dùng chung pool hay key riêng?
- [ ] Twitter login: operator cần login thủ công 1 lần qua noVNC (giống Grok workflow)
- [ ] `EnrichedSignalEvent` có cần thêm field `signal_source: str` để log không?
