# WhaleDataProvider — Design

Date: 2026-04-21  
Last updated: 2026-04-22  
Status: Implemented

---

## 1. Vấn đề

`WhaleAgent` (`whale_hunter`) hiện không có provider được inject — mọi `evaluate()` đều return `None`. Cần một `whale_data_provider` trả về danh sách market mà các top-performing wallet đang cùng bên trong cửa sổ thời gian gần đây.

---

## 2. Mục tiêu

Xây `WhaleDataProvider` trong `src/multi_agent/providers/whale_data_provider.py`:

- Đọc từ `WalletCopyRepository` (DynamoDB) — không cần monitor riêng
- Aggregate whale activity theo `market_id + side` trong cửa sổ thời gian configurable
- Fetch `question + yes_price` từ `PolymarketGammaClient` với in-memory cache
- Trả về tất cả market có đủ điều kiện

**Non-goals:**

- Không tạo `WalletActivityMonitor` riêng
- Không share queue với `WalletCopyRuntime`
- Không filter top-N output — trả về tất cả market đủ điều kiện

---

## 3. Prerequisite — methods đã có sẵn

Cả hai method dưới đây đã tồn tại trong codebase và không cần thêm:

| Method | File | Ghi chú |
|---|---|---|
| `WalletCopyRepository.get_recent_trades_for_wallet()` | `src/wallet_copy/repository.py` | Đã có |
| `WalletCopyRepository.list_all_wallet_profiles()` | `src/wallet_copy/repository.py` | Đã có |
| `PolymarketGammaClient.fetch_market_by_id()` | `src/ingestion/gamma_client.py` | Đã có |

`WalletTrade` model có đủ fields `market_id` và `side` ("YES"/"NO") — verified.

---

## 4. `WhaleDataProvider`

**File:** `src/multi_agent/providers/whale_data_provider.py`

### 4.1 Config

```python
@dataclass
class WhaleDataProviderConfig:
    within_minutes: int = 15          # cửa sổ thời gian tính whale activity
    min_wallet_score: float = 60.0    # ngưỡng score tối thiểu để tính là whale
    market_cache_ttl_seconds: int = 600  # TTL cache question+yes_price (10 phút)
```

### 4.2 Class

```python
_logger = logging.getLogger(__name__)

@dataclass
class _CachedMarket:
    raw: RawMarket
    fetched_at: datetime


class WhaleDataProvider:
    def __init__(
        self,
        *,
        repository: WalletCopyRepository,
        gamma_client: PolymarketGammaClient,
        config: WhaleDataProviderConfig | None = None,
    ) -> None:
        self._repo = repository
        self._gamma = gamma_client
        self._config = config or WhaleDataProviderConfig()
        self._market_cache: dict[str, _CachedMarket] = {}
```

### 4.3 `get_candidates()` — luồng chính

```python
async def get_candidates(self) -> list[MarketCandidate]:
    profiles = self._repo.list_all_wallet_profiles()
    whale_profiles = [p for p in profiles if p.score >= self._config.min_wallet_score]
    if not whale_profiles:
        return []

    # Aggregate: market_id → { side → set(wallet_address) }
    activity: dict[str, dict[str, set[str]]] = {}

    for profile in whale_profiles:
        try:                                          # [Fix 3] per-wallet isolation
            trades = self._repo.get_recent_trades_for_wallet(
                profile.address,
                within_minutes=self._config.within_minutes,
            )
        except Exception:
            _logger.warning("failed to fetch trades for wallet %s", profile.address, exc_info=True)
            continue
        for trade in trades:
            if trade.side not in {"YES", "NO"}:
                continue
            market_activity = activity.setdefault(trade.market_id, {"YES": set(), "NO": set()})
            market_activity[trade.side].add(profile.address)

    if not activity:
        return []

    # [Fix 1] Parallel fetch tất cả markets cùng lúc
    market_ids = list(activity.keys())
    raw_results = await asyncio.gather(
        *[self._fetch_market_cached(mid) for mid in market_ids],
        return_exceptions=True,
    )

    rows: list[MarketCandidate] = []
    for market_id, result in zip(market_ids, raw_results):
        if isinstance(result, BaseException) or result is None:
            continue
        raw_market: RawMarket = result
        sides = activity[market_id]
        dominant_side, dominant_wallets = _dominant_side(sides)
        dominant_count = len(dominant_wallets)
        total_count = len(sides.get("YES", set())) + len(sides.get("NO", set()))  # [Fix 2]
        rows.append(
            MarketCandidate(
                market_id=market_id,
                source_agent=self.SOURCE_AGENT,
                base_score=float(dominant_count),
                yes_price=raw_market.yes_price,
                tags=self._extract_tags(raw_market),
                metadata={
                    "question": raw_market.question,
                    "whale_count": dominant_count,         # dominant side (backward compat)
                    "dominant_whale_count": dominant_count, # explicit alias
                    "total_whale_count": total_count,      # both sides
                    "dominant_side": dominant_side,
                },
            )
        )
    return rows
```

**`_dominant_side(sides)`** — chọn bên có nhiều whale hơn:

```python
def _dominant_side(sides: dict[str, set[str]]) -> tuple[str, set[str]]:
    yes_wallets = sides.get("YES", set())
    no_wallets  = sides.get("NO",  set())
    if len(yes_wallets) >= len(no_wallets):
        return "YES", yes_wallets
    return "NO", no_wallets
```

Tie → YES (deterministic; edge case hiếm).

### 4.4 `__call__()` — dict format cho WhaleAgent

```python
async def __call__(self) -> list[dict[str, Any]]:
    candidates = await self.get_candidates()
    return [
        {
            "market_id": candidate.market_id,
            "question": str(candidate.metadata.get("question", "")),
            "whale_count": int(candidate.metadata.get("whale_count", 0)),
            "dominant_whale_count": int(candidate.metadata.get("dominant_whale_count", 0)),
            "total_whale_count": int(candidate.metadata.get("total_whale_count", 0)),
            "yes_price": float(candidate.yes_price or 0.0),
            "dominant_side": str(candidate.metadata.get("dominant_side", "YES")),
        }
        for candidate in candidates
    ]
```

### 4.5 In-memory cache với TTL và lazy eviction

```python
async def _fetch_market_cached(self, market_id: str) -> RawMarket | None:
    now = datetime.now(timezone.utc)
    self._evict_stale_cache(now)          # [Fix 8] lazy eviction
    cached = self._market_cache.get(market_id)
    if cached is not None:
        age = (now - cached.fetched_at).total_seconds()
        if age < self._config.market_cache_ttl_seconds:
            return cached.raw

    raw = await self._gamma.fetch_market_by_id(market_id)
    if raw is not None:
        self._market_cache[market_id] = _CachedMarket(raw=raw, fetched_at=now)
    return raw

def _evict_stale_cache(self, now: datetime) -> None:
    stale_keys = [
        key
        for key, entry in self._market_cache.items()
        if (now - entry.fetched_at).total_seconds() >= self._config.market_cache_ttl_seconds
    ]
    for key in stale_keys:
        del self._market_cache[key]
```

Cache được evict lazily mỗi khi có bất kỳ market nào được fetch. Số market whales theo dõi thường nhỏ (< 50) — không cần eviction policy phức tạp hơn.

---

## 5. Wiring vào `AgentOrchestrator`

**File:** `src/multi_agent/orchestrator.py`

```python
# Đã được wire trong __init__:
self._wcopy_repo = WalletCopyRepository()
self._whale_provider = WhaleDataProvider(
    repository=self._wcopy_repo,
    gamma_client=self._gamma_client,   # reuse PolymarketGammaClient đã có
)

# Trong _default_agent_factory, WhaleAgent:
WhaleAgent(
    interval=cfg.interval_seconds,
    config=cfg,
    gemini_client=self._gemini_client,
    whale_data_provider=self._whale_provider,
    name=name,
)
```

`WalletCopyRepository` không giữ connection liên tục — mỗi call tạo boto3 session tạm. Không cần teardown.

---

## 6. Data flow tổng thể

```
AgentOrchestrator.start()
  └── WhaleAgent.run_loop() [mỗi interval]
        └── WhaleAgent.evaluate()
              └── WhaleDataProvider.get_candidates()
                    ├── WalletCopyRepository.list_all_wallet_profiles()   [DynamoDB]
                    ├── WalletCopyRepository.get_recent_trades_for_wallet() × N  [DynamoDB]
                    │     └── Exception per wallet → log + skip (không dừng loop)
                    ├── aggregate: market_id + side → dominant_count + total_count
                    └── asyncio.gather(fetch_market_cached × M)   [Gamma API, parallel, cached]
                          └── return list[MarketCandidate]
              └── Gemini.chat() × len(rows)   [với web search]
              └── return AgentSignal | None
```

---

## 7. Edge cases

| Tình huống | Xử lý |
|---|---|
| DynamoDB empty (wcopy chưa chạy) | `list_all_wallet_profiles()` trả về `[]` → provider trả về `[]` → agent trả về `None` |
| Wallet có score ≥ 60 nhưng không có trade gần đây | `get_recent_trades_for_wallet()` trả về `[]` → bỏ qua wallet |
| `get_recent_trades_for_wallet()` raise exception | Log warning + `continue` → wallet bị bỏ qua, các wallet khác vẫn xử lý bình thường |
| YES whale và NO whale bằng nhau cho 1 market | `_dominant_side` ưu tiên YES |
| `fetch_market_by_id()` trả về `None` (market không active) | Bỏ qua market đó — không đưa vào output |
| `fetch_market_by_id()` raise `GammaAPIError` | `asyncio.gather(return_exceptions=True)` bắt exception → market bị skip, các market khác không bị ảnh hưởng |
| Cache stale (market đã đóng nhưng vẫn trong cache) | `_evict_stale_cache()` dọn dẹp entries hết TTL trước mỗi round fetch |
| `dominant_whale_count` vs `total_whale_count` | `dominant_whale_count` = số whale ở bên dominant; `total_whale_count` = tổng cả hai bên. Agent dùng `whale_count`/`dominant_whale_count`; dashboard có thể dùng `total_whale_count` |

---

## 8. Cấu trúc file

```
src/
  wallet_copy/
    repository.py          ← get_recent_trades_for_wallet() + list_all_wallet_profiles() đã có

  ingestion/
    gamma_client.py        ← fetch_market_by_id() đã có

  multi_agent/
    providers/
      whale_data_provider.py  ← IMPLEMENTED (asyncio.gather, error isolation, total_whale_count, cache eviction)
    orchestrator.py           ← WIRED (WhaleDataProvider + WalletCopyRepository)

tests/
  multi_agent/
    test_whale_data_provider.py  ← 11 tests (3 original + 8 mới)
```

---

## 9. Tests

| Test | Behaviour được lock |
|---|---|
| `test_whale_data_provider_aggregates_by_market_and_side` | Aggregation đúng theo market+side |
| `test_whale_data_provider_reuses_market_cache_within_ttl` | Cache TTL không fetch lại |
| `test_whale_data_provider_get_candidates_returns_source_metadata` | `source_agent` + `whale_count` trong metadata |
| `test_gamma_error_on_one_market_does_not_block_others` | `GammaAPIError` trên 1 market không chặn các market khác |
| `test_all_markets_fetched_in_parallel` | Tất cả N markets được fetch, mỗi market 1 lần |
| `test_total_whale_count_includes_both_sides` | `total_whale_count` = YES + NO wallets |
| `test_dominant_whale_count_matches_larger_side` | Dominant side là bên có nhiều hơn |
| `test_wallet_dynamo_error_is_isolated` | DynamoDB error trên 1 wallet không chặn các wallet khác |
| `test_all_wallets_raising_returns_empty` | Khi tất cả wallets fail → trả về `[]` |
| `test_stale_cache_entries_are_evicted` | Entry quá TTL bị xóa và re-fetch |
| `test_fresh_cache_entry_is_not_evicted` | Entry còn trong TTL không bị xóa |

---

## 10. Decision Log

| Quyết định | Alternatives | Lý do chọn |
|---|---|---|
| `asyncio.gather(return_exceptions=True)` thay vì sequential | Sequential, gather không bắt exception | Parallel tránh N×RTT; `return_exceptions=True` cô lập lỗi từng market |
| `total_whale_count` + `dominant_whale_count` cùng tồn tại | Chỉ dùng `total`, rename `whale_count` | `whale_count` giữ nguyên để backward-compat với WhaleAgent và tests; `total_whale_count` cho visibility |
| Per-wallet try/except + log warning | Propagate exception | DynamoDB lỗi từng wallet là transient; không nên làm hỏng toàn bộ evaluation cycle |
| Lazy eviction trong `_fetch_market_cached` | Background task, TTL-only (không evict) | Đơn giản, không cần background task; evict tại điểm access |
| Đọc từ DynamoDB (không dùng monitor) | A: tap queue wcopy; B: monitor riêng | Queue là private, không share được. Monitor riêng tốn thêm API call khi `RUN_MODE=all` |
| Stateless pull mỗi evaluate | Background prefetch cache | Interval WhaleAgent đủ lớn (≥ 60s), số wallet nhỏ — không cần complexity background task |
| `within_minutes=15` mặc định | 30 phút, 2 giờ | Signal whale 15 phút trước vẫn còn actionable; quá dài thì signal stale |
| `min_wallet_score=60` | 70 (mặc định wcopy), 80 | Net rộng hơn để không bỏ sót signal khi DynamoDB ít data |
| Trả về tất cả market đủ điều kiện | Top-N | WhaleAgent tự lọc qua Gemini — không cần filter cứng ở provider |
| `_dominant_side` tie → YES | Ngẫu nhiên, SKIP | Deterministic, đơn giản; edge case hiếm gặp |
| Cache `fetch_market_by_id` TTL 10 phút | Không cache, cache dài hơn | Question không đổi; yes_price có thể stale nhẹ nhưng agent dùng Gemini để assess — acceptable |
