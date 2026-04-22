# SniperSignalProvider — Design Document

Date: 2026-04-21  
Status: **Superseded** — xem `2026-04-21-sniper-domain-agnostic-redesign.md` cho thiết kế hiện hành  
Author: brainstorming session

> **Note (2026-04-21):** Design này mô tả phiên bản BTC-only ban đầu. Sau khi phân tích overlap coordination, sniper đã được redesign thành domain-agnostic (xóa `btc_keyword`, thêm `top_n`, tăng `min_gap=0.20`). Tài liệu này giữ lại để tham chiếu lịch sử.

---

## 1. Understanding Summary

- **What:** `SniperSignalProvider` — callable async provider injected vào `SniperAgent.raw_signal_provider`
- **Why:** SniperAgent hiện tại có `raw_signal_provider=None`, cần provider thật để emit signal
- **Market source:** `PolymarketGammaClient.fetch_markets()` trực tiếp, filter BTC bằng keyword đơn giản
- **Signal logic:** Distance-based confidence từ `yes_price`, không dùng OHLCV, không dùng `BTCSignalEngine`
- **Non-goals:** Không có OHLCV, không có history, không reuse `BTCMarketFinder`, không cache

---

## 2. Architecture

### Files

| File | Action |
|---|---|
| `src/multi_agent/providers/sniper_signal_provider.py` | MỚI — `SniperSignalProvider` + `SniperSignalProviderConfig` |
| `src/multi_agent/orchestrator.py` | Sửa — khởi tạo provider + wire vào `SniperAgent` |

### Component diagram

```
SniperSignalProviderConfig  (dataclass)
├── btc_keyword: str = "btc"
├── min_gap: float = 0.15          # ngưỡng |yes_price − 0.5| tối thiểu
├── min_liquidity: float = 1000.0  # USD
└── min_volume: float = 5000.0     # USD

SniperSignalProvider
├── __init__(gamma_client, config=None)
├── __call__() → dict | None       ← inject vào SniperAgent.raw_signal_provider
├── _passes_filter(RawMarket) → bool
├── _compute_confidence(yes_price: float) → float
└── _to_signal(RawMarket) → dict
```

### Data flow

```
__call__()
  → gamma.fetch_markets(active_only=True)
  → filter mỗi market: keyword + liquidity + volume + min_gap
  → if danh sách rỗng → return None
  → pick market có confidence cao nhất
  → return signal dict
```

---

## 3. Signal Computation Detail

### Filter

```python
def _passes_filter(self, m: RawMarket) -> bool:
    cfg = self._config
    return (
        cfg.btc_keyword.lower() in m.question.lower()
        and m.liquidity >= cfg.min_liquidity
        and m.volume >= cfg.min_volume
        and abs(m.yes_price - 0.5) > cfg.min_gap
    )
```

### Confidence (distance-based, linear)

```
gap  = |yes_price − 0.5|
conf = (gap − min_gap) / (0.5 − min_gap)   clamped to [0, 1]
```

| yes_price | gap  | conf (min_gap=0.15) |
|-----------|------|---------------------|
| 0.72      | 0.22 | 0.20                |
| 0.80      | 0.30 | 0.43                |
| 0.95      | 0.45 | 0.86                |
| 0.28      | 0.22 | 0.20 (NO)           |

### Direction

```
yes_price > 0.5  → "YES"
yes_price < 0.5  → "NO"
yes_price == 0.5 → filtered out (gap = 0 ≤ min_gap)
```

### Output schema

```json
{
  "market_id": "<market_id>",
  "direction": "YES | NO",
  "confidence": 0.20,
  "size": 0.0,
  "yes_price": 0.72,
  "indicators": {}
}
```

---

## 4. Implementation Sketch

```python
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from src.ingestion.gamma_client import PolymarketGammaClient, RawMarket


@dataclass
class SniperSignalProviderConfig:
    btc_keyword: str = "btc"
    min_gap: float = 0.15
    min_liquidity: float = 1_000.0
    min_volume: float = 5_000.0


class SniperSignalProvider:
    def __init__(
        self,
        *,
        gamma_client: PolymarketGammaClient,
        config: SniperSignalProviderConfig | None = None,
    ) -> None:
        self._gamma = gamma_client
        self._config = config or SniperSignalProviderConfig()

    async def __call__(self) -> dict[str, Any] | None:
        markets = await self._gamma.fetch_markets(active_only=True)
        candidates = [m for m in markets if self._passes_filter(m)]
        if not candidates:
            return None
        best = max(candidates, key=lambda m: abs(m.yes_price - 0.5))
        return self._to_signal(best)

    def _passes_filter(self, m: RawMarket) -> bool:
        cfg = self._config
        return (
            cfg.btc_keyword.lower() in m.question.lower()
            and m.liquidity >= cfg.min_liquidity
            and m.volume >= cfg.min_volume
            and abs(m.yes_price - 0.5) > cfg.min_gap
        )

    def _compute_confidence(self, yes_price: float) -> float:
        gap = abs(yes_price - 0.5)
        denom = 0.5 - self._config.min_gap
        return min((gap - self._config.min_gap) / denom, 1.0)

    def _to_signal(self, m: RawMarket) -> dict[str, Any]:
        direction = "YES" if m.yes_price > 0.5 else "NO"
        return {
            "market_id": m.market_id,
            "direction": direction,
            "confidence": self._compute_confidence(m.yes_price),
            "size": 0.0,
            "yes_price": m.yes_price,
            "indicators": {},
        }
```

---

## 5. Orchestrator Wiring

### Thêm vào `__init__` (sau `_whale_provider`):

```python
from .providers.sniper_signal_provider import SniperSignalProvider

self._sniper_provider = SniperSignalProvider(gamma_client=self._gamma_client)
```

### Thay thế trong `_default_agent_factory` cho `"sniper"`:

```python
if name == "sniper":
    return SniperAgent(
        interval=cfg.interval_seconds,
        config=cfg,
        gemini_client=self._gemini_client,
        raw_signal_provider=self._sniper_provider,
        name=name,
    )
```

---

## 6. Edge Cases

| Scenario | Behavior |
|---|---|
| Gamma API trả về [] (không có market) | `candidates=[]` → return `None` → agent trả `None` |
| Không có market nào pass filter | return `None` |
| `yes_price` chính xác = 0.5 | filtered out bởi `min_gap > 0` |
| `min_gap` được set = 0 | `denom = 0.5`, formula vẫn hợp lệ |
| Nhiều market pass filter cùng confidence | `max()` chọn deterministic theo iteration order |
| Gemini filter nhận `indicators={}` | Valid — SniperAgent Gemini prompt nhận dict rỗng, vẫn validate `direction/confidence` |

---

## 7. Non-Functional Assumptions

- **Latency:** 1 Gamma API call mỗi `evaluate()` — acceptable với interval ≥ 60s
- **No persistence:** Provider stateless, không cache, không DB
- **Thread safety:** N/A — single asyncio event loop
- **Config override:** `SniperSignalProviderConfig` có thể được pass từ ngoài nếu cần tune thresholds

---

## 8. Decision Log

| # | Quyết định | Alternatives considered | Lý do chọn |
|---|---|---|---|
| 1 | Không dùng `BTCSignalEngine` | Reuse OHLCV + exchange factory | Tránh dependency CCXT runtime, provider đơn giản hơn |
| 2 | Không cache market list | Cache TTL 5 phút | Interval agent ≥ 60s, Gamma API call rẻ, YAGNI |
| 3 | Distance-based confidence | Hard threshold | Continuous output, không mất edge khi yes_price gần threshold |
| 4 | Trả 1 signal tốt nhất | Trả list tất cả candidates | SniperAgent contract nhận 1 dict duy nhất |
| 5 | `size=0.0` | Tính size dựa trên confidence | Sizing thuộc execution layer (EnsembleVoter / gateway) |
| 6 | `indicators={}` | Fake giá trị RSI/EMA | Honest — không manufacture data, Gemini xử lý được dict rỗng |
| 7 | Filter bằng keyword đơn giản | Reuse `BTCMarketFinder` | Tránh dependency vào `BTCAutoConfig`, provider độc lập hơn |

---

## 9. Next Steps (implementation)

1. Tạo `src/multi_agent/providers/sniper_signal_provider.py` theo sketch ở mục 4
2. Sửa `src/multi_agent/orchestrator.py` theo mục 5
3. Cập nhật status trong `src/multi_agent/docs/2026-04-20-multi-agent-runtime-provider-mapping.md` (section 3.4 + bảng mapping)
4. Viết unit test: mock `gamma.fetch_markets()`, kiểm tra filter + confidence + edge cases
