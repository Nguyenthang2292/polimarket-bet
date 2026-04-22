# PolymarketGammaClient + NewsMarketProvider — Design

Date: 2026-04-21
Last updated: 2026-04-22
Status: Implemented

---

## 1. Vấn đề

`NewsAgent` (`news_reader`) hiện không có provider nào được inject, nên mọi `evaluate()` đều return `None`. Docs gợi ý nối `BTCMarketFinder` — nhưng finder đó chỉ tìm crypto/BTC market, bỏ qua toàn bộ politics, economics, AI/tech, sports và các category khác trên Polymarket.

Đồng thời, hai client hiện tại (`BTCMarketFinder` và `PolymarketClient`) đang **duplicate** logic gọi Gamma API:

| Client | Endpoint | Vấn đề |
|---|---|---|
| `BTCMarketFinder._fetch_active_markets()` | `GET /markets` | Tự gọi HTTP, không paginate |
| `PolymarketClient._fetch_markets()` | `GET /markets` | Tự gọi HTTP, có paginate |

---

## 2. Mục tiêu

1. Tạo `PolymarketGammaClient` trong `src/ingestion/` làm **nguồn HTTP duy nhất** cho Gamma `/markets`.
2. Refactor `BTCMarketFinder` và `PolymarketClient` để inject và dùng client chung này.
3. Tạo `NewsMarketProvider` trong `src/multi_agent/providers/` — lấy top 5–10 market theo composite score, trả về cho `NewsAgent`.

**Non-goals:**
- Không thay thế filter/parse logic domain-specific của `BTCMarketFinder` hay `PolymarketClient`.
- Không thay thế pipeline enrichment/signal hiện có.
- Không thêm abstraction layer (interface/repository) — YAGNI.

---

## 3. `PolymarketGammaClient`

**File mới:** `src/ingestion/gamma_client.py`

### 3.1 `RawMarket` dataclass

```python
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True)
class RawMarket:
    market_id: str
    condition_id: str
    question: str           # câu hỏi thị trường
    yes_price: float        # implied_prob_yes (0.0–1.0)
    liquidity: float        # USD liquidity
    volume: float           # USD volume tổng
    closes_at: datetime     # UTC
    token_yes: str
    token_no: str
    tags: frozenset[str] = field(default_factory=frozenset)  # tag slugs/ids từ API
```

`RawMarket` là raw data — không có domain logic. Các tầng trên tự parse/filter từ đây.

### 3.2 `PolymarketGammaClient`

```python
GAMMA_BASE = "https://gamma-api.polymarket.com"
PAGE_LIMIT  = 500

class GammaAPIError(Exception):
    pass


class PolymarketGammaClient:
    def __init__(self, timeout: float = 10.0) -> None:
        self._timeout = timeout

    async def fetch_markets(
        self,
        *,
        active_only: bool = True,
        order: str = "endDate",
        end_date_min: datetime | None = None,
        limit: int | None = None,
    ) -> list[RawMarket]:
        ...
```

**Tham số:**

| Tham số | Mặc định | Ghi chú |
|---|---|---|
| `active_only` | `True` | Thêm `active=true&closed=false` vào query |
| `order` | `"endDate"` | Sắp xếp theo ngày đóng, lấy market sắp hết hạn trước |
| `end_date_min` | `None` | Nếu truyền, thêm param `end_date_min=<ISO>` (dùng bởi BTCMarketFinder) |
| `limit` | `None` | `None` = paginate đến hết; số cụ thể = dừng sau khi đủ |

**Pagination:** giữ nguyên logic của `PolymarketClient._fetch_markets()` — loop offset 500/page, break khi response trả về ít hơn `PAGE_LIMIT`.

**Parse `RawMarket`** từ raw dict:

```python
def _parse_raw(self, payload: dict[str, Any]) -> RawMarket | None:
    market_id = str(payload.get("id") or "").strip()
    condition_id = str(payload.get("conditionId") or "").strip()
    question = str(payload.get("question") or payload.get("title") or "").strip()
    if not market_id or not question:
        return None

    token_ids = _parse_token_ids(payload.get("clobTokenIds"))
    if len(token_ids) < 2:
        return None

    closes_at = _parse_closes_at(payload)
    if closes_at is None:
        return None

    yes_price  = _coerce_float(payload.get("outcomePrices"), index=0)   # first outcome = YES
    liquidity  = _coerce_float(payload.get("liquidity"))
    volume     = _coerce_float(payload.get("volume"))
    tags       = _extract_tags(payload)

    return RawMarket(
        market_id=market_id,
        condition_id=condition_id,
        question=question,
        yes_price=yes_price,
        liquidity=liquidity,
        volume=volume,
        closes_at=closes_at,
        token_yes=token_ids[0],
        token_no=token_ids[1],
        tags=frozenset(tags),
    )
```

Helper `_extract_tags` lấy slug từ `tags[]` array trong raw payload (field `slug` hoặc `id`).

---

## 4. Refactor `BTCMarketFinder`

**File:** `src/btc_auto/market_finder.py`

### Thay đổi

1. `__init__` nhận thêm tham số `gamma_client: PolymarketGammaClient | None = None`.
   - Nếu `None` thì tự tạo `PolymarketGammaClient(timeout=self._timeout)` — backward compatible.

2. Xóa `_fetch_active_markets()` — thay bằng:

```python
async def _fetch_raw_markets(self) -> list[RawMarket]:
    return await self._gamma.fetch_markets(
        active_only=True,
        order="endDate",
        end_date_min=_utc_now(),
    )
```

3. `find_active_markets()` và `find_symbol_candidates()` gọi `_fetch_raw_markets()`, sau đó tự parse `RawMarket` → `Market` bằng filter logic hiện có.

**Lưu ý mapping `RawMarket` → dict cho `_parse_market()`:**

`_parse_market()` hiện tại nhận `dict[str, Any]`. Cần thêm một bước convert `RawMarket` → dict hoặc refactor `_parse_market()` để nhận `RawMarket` trực tiếp. Khuyến nghị: **thêm overload** nhận `RawMarket` để tránh breaking change.

---

## 5. Refactor `PolymarketClient`

**File:** `src/ingestion/polymarket_client.py`

### Thay đổi

1. `__init__` nhận thêm `gamma_client: PolymarketGammaClient | None = None` (tự tạo nếu None).

2. Xóa `_fetch_markets()` — thay bằng:

```python
async def _fetch_raw_markets(self) -> list[RawMarket]:
    return await self._gamma.fetch_markets(active_only=True)
```

3. `fetch_sports_markets()` gọi `_fetch_raw_markets()`, sau đó apply filter sports tags như hiện tại.

**Lưu ý:** `fetch_sports_markets()` cần `sports_tags_by_id` từ `_fetch_sports_tags_by_id()` để filter. Bước đó giữ nguyên — chỉ thay phần `_fetch_markets()` bằng `_fetch_raw_markets()`.

Mapping `RawMarket.tags` vs sports tag IDs: `RawMarket.tags` chứa tag IDs/slugs từ payload, dùng trực tiếp để check với `sports_tags_by_id` thay vì `_extract_market_tag_ids(raw_dict)`.

---

## 6. `NewsMarketProvider`

**File mới:** `src/multi_agent/providers/news_market_provider.py`

### 6.1 Composite Score

Mỗi `RawMarket` được tính một score tổng hợp từ 3 thành phần, mỗi thành phần normalized về `[0, 1]`:

```
score = w_liquidity  * norm_liquidity(m)
      + w_horizon    * norm_horizon(m)
      + w_uncertainty* norm_uncertainty(m)
```

**Giá trị weight mặc định** (configurable):

| Thành phần | Weight | Công thức |
|---|---|---|
| `liquidity` | 0.4 | `min(liquidity / LIQUIDITY_CAP, 1.0)` với `LIQUIDITY_CAP = 50_000` |
| `horizon` | 0.3 | `1 - min(hours_to_close / HORIZON_CAP, 1.0)` với `HORIZON_CAP = 168h (7 ngày)` — market sắp hết hạn hơn được điểm cao hơn |
| `uncertainty` | 0.3 | `1 - abs(yes_price - 0.5) * 2` — yes_price=0.5 được điểm 1.0, yes_price=0.0/1.0 được điểm 0.0 |

Market bị loại trước khi score nếu:
- `closes_at` đã qua (expired)
- `liquidity < MIN_LIQUIDITY` (mặc định: `500` USD) — tránh market rác

### 6.2 Class

> **Note (2026-04-22):** Implementation xây thêm `get_candidates()` public method trả về `list[MarketCandidate]` cho `OverlapCoordinator`. Sketch dưới đây đã được cập nhật để phản ánh pattern thực tế.

```python
_logger = logging.getLogger(__name__)


@dataclass
class NewsMarketProviderConfig:
    top_n: int = 10
    min_liquidity: float = 500.0
    liquidity_cap: float = 50_000.0
    horizon_cap_hours: float = 168.0
    weight_liquidity: float = 0.4   # ← ba weights nên cộng lại = 1.0
    weight_horizon: float = 0.3     #   để score nằm trong [0, 1]
    weight_uncertainty: float = 0.3 #   (không được validate tự động)


class NewsMarketProvider:
    SOURCE_AGENT = "news_reader"

    def __init__(
        self,
        gamma_client: PolymarketGammaClient,
        config: NewsMarketProviderConfig | None = None,
    ) -> None:
        self._gamma = gamma_client
        self._config = config or NewsMarketProviderConfig()

    async def get_candidates(self) -> list[MarketCandidate]:
        """
        Trả về TOÀN BỘ scored pool (không cap top_n) — intentional.
        OverlapCoordinator cần full pool để tính diversity score.
        top_n chỉ được áp dụng trong __call__() cho NewsAgent.

        Khác với SniperProvider (cap trong get_candidates()) vì:
        - SniperProvider: N candidates có thể rất lớn khi scan toàn bộ Polymarket
        - NewsProvider: filtered pool thường nhỏ hơn và coordinator cần đủ diversity
        """
        markets = await self._gamma.fetch_markets(active_only=True, order="endDate")
        # Single now reference — filter (_normalize_market) và score dùng cùng instant
        # để tránh skew khi closes_at rơi đúng trong window của loop
        now = datetime.now(timezone.utc)
        candidates: list[MarketCandidate] = []
        for market in markets:
            normalized = self._normalize_market(market, now)
            if normalized is None:
                continue
            score = self._score(normalized, now)
            candidates.append(MarketCandidate(...))
        candidates.sort(key=lambda item: item.base_score, reverse=True)
        return candidates  # unbounded

    async def __call__(self) -> list[dict[str, Any]]:
        candidates = await self.get_candidates()
        top = candidates[: self._config.top_n]
        _logger.info("news_provider_candidates_passed=%s", len(top))
        return [self._to_news_item(candidate) for candidate in top]

    def _normalize_market(self, market: RawMarket, now: datetime) -> RawMarket | None:
        """
        Nhận `now` từ caller — không tự gọi datetime.now() để đảm bảo
        filter và score dùng cùng một time reference.
        """
        closes_at = market.closes_at
        if closes_at.tzinfo is None:
            closes_at = closes_at.replace(tzinfo=timezone.utc)
        if closes_at <= now:
            return None
        if market.liquidity < self._config.min_liquidity:
            return None
        return RawMarket(market_id=market.market_id, ...)

    def _score(self, m: RawMarket, now: datetime) -> float:
        cfg = self._config
        liq   = min(m.liquidity / cfg.liquidity_cap, 1.0)
        hours = (m.closes_at - now).total_seconds() / 3600
        hor   = 1.0 - min(hours / cfg.horizon_cap_hours, 1.0)
        unc   = 1.0 - abs(m.yes_price - 0.5) * 2.0
        return cfg.weight_liquidity * liq + cfg.weight_horizon * hor + cfg.weight_uncertainty * unc
```

**Weight validation note:** Ba weights không được tự động validate. Với default values (0.4 + 0.3 + 0.3 = 1.0), score nằm trong `[0, 1]`. Nếu operator config sai (ví dụ ba weights đều = 0.5), score có thể > 1.0 — ranking vẫn đúng (relative) nhưng absolute score mất ý nghĩa.

### 6.3 Wiring vào `AgentOrchestrator`

Trong `src/multi_agent/orchestrator.py`, tại `_default_agent_factory` (hoặc constructor), inject provider:

```python
from src.ingestion.gamma_client import PolymarketGammaClient
from src.multi_agent.providers.news_market_provider import (
    NewsMarketProvider,
    NewsMarketProviderConfig,
)

gamma_client = PolymarketGammaClient(timeout=10.0)
news_provider = NewsMarketProvider(gamma_client=gamma_client)

# Truyền vào NewsAgent:
NewsAgent(
    interval=config.agents["news_reader"].interval,
    config=config.agents["news_reader"].runtime,
    gemini_client=gemini_client,
    market_provider=news_provider,
)
```

---

## 7. Cấu trúc file sau khi hoàn thành

```
src/
  ingestion/
    gamma_client.py          ← MỚI: PolymarketGammaClient + RawMarket
    polymarket_client.py     ← Sửa: inject gamma_client, xóa _fetch_markets()
    worker.py                (không đổi)

  btc_auto/
    market_finder.py         ← Sửa: inject gamma_client, xóa _fetch_active_markets()

  multi_agent/
    providers/
      __init__.py            ← MỚI (empty hoặc re-export)
      news_market_provider.py← MỚI: NewsMarketProvider + NewsMarketProviderConfig
    orchestrator.py          ← Sửa: wire NewsMarketProvider vào NewsAgent
```

---

## 8. Sequence triển khai (khuyến nghị)

| Bước | File | Mô tả |
|---|---|---|
| 1 | `src/ingestion/gamma_client.py` | Tạo `RawMarket` + `PolymarketGammaClient` với test đầy đủ |
| 2 | `src/ingestion/polymarket_client.py` | Inject gamma_client, xóa `_fetch_markets()`, chạy lại test hiện có |
| 3 | `src/btc_auto/market_finder.py` | Inject gamma_client, xóa `_fetch_active_markets()`, chạy lại test |
| 4 | `src/multi_agent/providers/news_market_provider.py` | Tạo provider + unit test scoring logic |
| 5 | `src/multi_agent/orchestrator.py` | Wire provider vào NewsAgent |
| 6 | Integration test | Chạy `NewsMarketProvider` với Gamma API thật, verify top-N output |

Bước 1 phải hoàn thành trước bước 2 và 3. Bước 4 độc lập với 2 và 3 (chỉ cần bước 1). Bước 5 phụ thuộc bước 4.

---

## 9. Decision Log

| Quyết định | Alternatives | Lý do chọn |
|---|---|---|
| `PolymarketGammaClient` là thin HTTP client, không có domain logic | Fat client với filter methods built-in | Single responsibility — mỗi domain tự filter, client chỉ biết HTTP |
| `RawMarket` là frozen dataclass | Dict, Pydantic model | Immutable, lightweight, không cần validation ở tầng này |
| `NewsMarketProvider` inject `PolymarketGammaClient` trực tiếp (không qua `BTCMarketFinder`) | Dùng lại BTCMarketFinder | Finder chỉ trả crypto market — đây là lý do chính của toàn bộ refactor này |
| Composite score 3 thành phần (liquidity, horizon, uncertainty) | Chỉ dùng 1 tiêu chí | Mỗi thành phần capture một góc khác nhau của "market đáng trade" |
| `weight_liquidity=0.4` cao nhất | Equal weights | Liquidity thấp = khó execute, risk slippage — ưu tiên thị trường đủ lớn trước |
| `NewsMarketProviderConfig` là dataclass configurable | Hardcode constants | Cho phép tune qua `control_config.yaml` sau này mà không sửa code |
| Backward compatible: `gamma_client=None` tự tạo | Breaking change | `BTCMarketFinder` và `PolymarketClient` vẫn dùng được mà không cần update caller ngay |
| `get_candidates()` trả về full pool (không cap `top_n`) | Cap trong `get_candidates()` như SniperProvider | `OverlapCoordinator` cần đủ diversity từ news — capping sớm giảm overlap signal; `top_n` chỉ áp dụng cho NewsAgent |
| `_normalize_market(market, now)` nhận `now` làm tham số | Tự gọi `datetime.now()` bên trong | Đảm bảo filter và score dùng cùng time reference — tránh skew khi `closes_at` gần với `now` trong loop |

---

## 10. Post-Implementation Fixes (2026-04-22)

| # | Issue | Fix |
|---|---|---|
| F1 | `_normalize_market()` gọi `datetime.now()` riêng biệt → filter và score dùng khác `now` | Thêm tham số `now: datetime` vào signature, caller truyền vào |
| F2 | Không có logging → operator không biết bao nhiêu market được chọn | Thêm `_logger = logging.getLogger(__name__)` và `_logger.info("news_provider_candidates_passed=%s", len(top))` trong `__call__()` |

## 11. Tests

| Test | Behaviour được lock |
|---|---|
| `test_news_market_provider_filters_and_ranks` | Filter expired + illiquid; ranking đúng theo composite score |
| `test_news_market_provider_top_n_limit` | `__call__()` áp dụng top_n cap |
| `test_news_market_provider_get_candidates_returns_full_scored_pool` | `get_candidates()` trả về full pool (không cap) |
| `test_normalize_market_uses_shared_now_for_filter_and_score` | Market trong tương lai gần không bị filter và score dương |
| `test_expired_market_is_filtered_out_not_scored` | `closes_at == now` bị filter (≤ now) |
| `test_naive_datetime_gets_utc_timezone_applied` | Naive datetime được gán UTC timezone |
| `test_call_logs_candidates_passed` | `__call__()` emit log với số candidates thực tế |
| `test_call_logs_zero_when_no_candidates_pass` | Log `=0` khi không có market nào pass |
