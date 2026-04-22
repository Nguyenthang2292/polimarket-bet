# Multi-Agent Runtime Provider Mapping

Date: 2026-04-20  
Last updated: 2026-04-22  
Status: Tất cả agents + providers hoàn thành. Execution gateway wired. Overlap hard gate bật mặc định.

Related design:

- `src/multi_agent/docs/2026-04-21-agent-overlap-coordination-design.md`
- `src/multi_agent/docs/2026-04-21-agent-overlap-coordination-implementation-todo.md`

## 1) Kết luận quan trọng (code hiện tại)

1. Framework orchestration đã hoàn chỉnh ở mức core:
   - BaseAgent loop → EventBus → EnsembleVoter → SignalStore → DynamoDB.
   - CapitalTracker và HealthMonitor đang hoạt động đúng flow.

2. Runtime mặc định chưa nối data provider cho agents:
   - ~~Trong AgentOrchestrator, các dependency provider đều đang để None.~~
   - **NewsAgent đã được inject provider thật** (2026-04-21): `NewsMarketProvider` → `PolymarketGammaClient`.
   - **WhaleAgent đã được inject provider thật** (2026-04-21): `WhaleDataProvider` → `WalletCopyRepository` + `PolymarketGammaClient`.
   - **ArbitrageAgent và CopycatAgent đã được inject provider thật** (2026-04-22).

2.1 Overlap coverage hiện tại đã có hard gate:

- `OverlapCoordinator` tạo focus set từ enabled focus-aware providers.
- `focus_size=0` nghĩa là toàn bộ candidate universe sau merge.
- `per_agent_focus_quota=0` nghĩa là mỗi enabled focus-capable agent evaluate toàn bộ focus set.
- `min_coverage_agents=0` nghĩa là consensus yêu cầu toàn bộ healthy agents đã cover market.

1. Consensus engine đã sẵn sàng:
   - Ngưỡng consensus động: `max(min_consensus, healthy_count * 0.5)`.
   - Có chống double-execute theo market (`active_consensuses`).

2. Execution layer đã được wiring (2026-04-22):
   - `ExecutionGateway` Protocol + `PolymarketExecutionGateway` trong `src/multi_agent/execution_gateway.py`.
   - `EnsembleVoter` nhận optional `execution_gateway`, gọi sau khi `save_consensus`.
   - Bật bằng `execution_enabled: true` trong `control_config.yaml` (default `false` — dry-run).
   - Chi tiết: `src/multi_agent/docs/2026-04-22-execution-gateway-design.md`.

3. Config multi_agent đang bật các agent:
   - Bật: `news_reader`, `arbitrage`, `sniper`, `whale_hunter`, `copycat`.
   - Tắt mặc định: `reader`.

## 2) Agent mechanism tóm tắt

- Mỗi agent chạy trong coroutine riêng thông qua `BaseAgent.run_loop()`.
- Mỗi chu kỳ:
  - Gọi `evaluate()`.
  - Nếu có AgentSignal thì publish SignalEvent lên EventBus.
  - Nếu lỗi thì tăng `consecutive_errors` và đổi status `HEALTHY/DEGRADED/FAILED`.
  - Sleep theo interval (có exponential backoff khi lỗi).

- EnsembleVoter subscribe event `agent_signal`:
  - Upsert signal vào SignalStore (TTL/decay).
  - Persist signal vào DynamoDB (SignalHistoryRepository).
  - Đánh giá consensus theo `market_id`.
  - Nếu đạt ngưỡng thì reserve capital ensemble và persist consensus.

## 3) Provider cần inject + schema tối thiểu + module nguồn để nối runtime thật

### 3.1 NewsAgent (name: news_reader) ✅ HOÀN THÀNH

Provider đã inject: `NewsMarketProvider` (callable async).

**Files đã tạo/sửa (2026-04-21):**

| File | Thay đổi |
|---|---|
| `src/ingestion/gamma_client.py` | MỚI — `PolymarketGammaClient` + `RawMarket` dataclass |
| `src/ingestion/polymarket_client.py` | Refactor — inject `PolymarketGammaClient`, xóa `_fetch_markets()` nội bộ |
| `src/btc_auto/market_finder.py` | Refactor — inject `PolymarketGammaClient`, xóa `_fetch_active_markets()` nội bộ |
| `src/multi_agent/providers/news_market_provider.py` | MỚI — `NewsMarketProvider` + `NewsMarketProviderConfig` |
| `src/multi_agent/orchestrator.py` | Sửa — wire `NewsMarketProvider` vào `NewsAgent` |

**Cơ chế hoạt động:**

- `PolymarketGammaClient.fetch_markets()` lấy **tất cả category** (không filter theo domain) từ Gamma API với pagination.
- `NewsMarketProvider.__call__()` filter market expired + `liquidity < 500 USD`, sau đó xếp hạng theo composite score và trả về top 10.
- Composite score = `0.4 × liquidity_norm + 0.3 × horizon_norm + 0.3 × uncertainty_norm`
  - `liquidity_norm`: `min(liquidity / 50_000, 1.0)`
  - `horizon_norm`: ưu tiên market sắp hết hạn — `1 - min(hours / 168, 1.0)`
  - `uncertainty_norm`: ưu tiên yes_price gần 0.5 — `1 - |yes_price - 0.5| × 2`
- Config có thể tune qua `NewsMarketProviderConfig` (top_n, weights, caps).

Schema output trả về `NewsAgent`:

```json
{
  "id": "<market_id>",
  "question": "<market question>",
  "yes_price": 0.0,
  "end_date": "<iso datetime>"
}
```

### 3.2 ReaderAgent (name: reader)

Provider cần inject:

- `context_provider`: callable async/sync trả về list payload evidence.

Schema input tối thiểu cho mỗi payload:

```json
{
  "market_id": "<market_id>",
  "question": "<market question>",
  "evidence": ["doc sentence 1", "doc sentence 2"]
}
```

Đề xuất module nguồn trong repo:

- RAG/doc reasoning:
  - `src/iching/rag/chain.py`
  - `src/iching/rag/knowledge_loader.py`
- Có thể kết hợp enrichment cho text context:
  - `src/enrichment/enrichment_service.py` (raw_analysis / narrative)

Lưu ý:

- ReaderAgent đang disabled by default trong `control_config.yaml`.

### 3.3 WhaleAgent (name: whale_hunter) ✅ HOÀN THÀNH

Provider đã inject: `WhaleDataProvider` (callable async).

**Files đã tạo/sửa (2026-04-21):**

| File | Thay đổi |
|---|---|
| `src/wallet_copy/repository.py` | Sửa — thêm `get_recent_trades_for_wallet(address, within_minutes)` |
| `src/ingestion/gamma_client.py` | Sửa — thêm `fetch_market_by_id(market_id) -> RawMarket \| None` |
| `src/multi_agent/providers/whale_data_provider.py` | MỚI — `WhaleDataProvider` + `WhaleDataProviderConfig` |
| `src/multi_agent/orchestrator.py` | Sửa — wire `WhaleDataProvider` + `WalletCopyRepository` vào `WhaleAgent` |

**Cơ chế hoạt động:**

- Đọc từ `WalletCopyRepository` (DynamoDB) — không tạo monitor riêng, không share queue với `WalletCopyRuntime`.
- `list_all_wallet_profiles()` → lọc wallet có `score ≥ 60` (configurable).
- Với mỗi whale wallet, gọi `get_recent_trades_for_wallet(within_minutes=15)` → tập hợp trade gần đây.
- Aggregate theo `market_id + side` → đếm số wallet cùng bên (whale_count).
- Với mỗi market có activity, fetch `question + yes_price` từ `PolymarketGammaClient.fetch_market_by_id()` — cache in-memory TTL 10 phút.
- Trả về tất cả market đủ điều kiện (không filter top-N).

**Config `WhaleDataProviderConfig`:**

| Field | Mặc định | Ý nghĩa |
|---|---|---|
| `within_minutes` | 15 | Cửa sổ thời gian tính whale activity |
| `min_wallet_score` | 60.0 | Ngưỡng score tối thiểu để tính là whale |
| `market_cache_ttl_seconds` | 600 | TTL cache question+yes_price |

Schema output trả về `WhaleAgent`:

```json
{
  "market_id": "<market_id>",
  "question": "<market question>",
  "whale_count": 2,
  "yes_price": 0.65,
  "dominant_side": "YES"
}
```

**Edge cases:**

- DynamoDB empty (wcopy chưa chạy) → trả về `[]` → agent return `None`
- YES whale = NO whale (tie) → ưu tiên YES
- `fetch_market_by_id()` trả về `None` (market không active) → bỏ qua market đó

### 3.4 SniperAgent (name: sniper) ✅ HOÀN THÀNH

Provider đã inject: `SniperSignalProvider` (callable async).

> **Redesign (2026-04-21):** Provider đã được chuyển từ BTC-only sang domain-agnostic. Chi tiết: `src/multi_agent/docs/2026-04-21-sniper-domain-agnostic-redesign.md`

**Files đã tạo/sửa (2026-04-21):**

| File | Thay đổi |
|---|---|
| `src/multi_agent/providers/sniper_signal_provider.py` | MỚI → REDESIGN — xóa `btc_keyword`, thêm `top_n`, tăng `min_gap=0.20`, domain-agnostic |
| `src/multi_agent/orchestrator.py` | Sửa — wire `SniperSignalProvider` vào `SniperAgent.raw_signal_provider` |

**Cơ chế hoạt động (sau redesign):**

- `SniperSignalProvider.get_candidates()` gọi `PolymarketGammaClient.fetch_markets(active_only=True)` trực tiếp.
- Filter market theo (không có domain filter):
  - `liquidity >= min_liquidity`
  - `volume >= min_volume`
  - `abs(yes_price - 0.5) > min_gap`
- Sort theo confidence giảm dần → lấy top `top_n` candidates.
- `__call__()` trả `list[dict]` — tất cả candidates pass filter (không chỉ best-1).

Schema output thực tế từ `SniperSignalProvider`:

```json
{
  "market_id": "<market_id>",
  "direction": "YES|NO",
  "confidence": 0.0,
  "size": 0.0,
  "yes_price": 0.0,
  "indicators": {}
}
```

> `indicators` luôn là `{}` — không dùng OHLCV, Gemini filter vẫn xử lý được dict rỗng.

**Config `SniperSignalProviderConfig` (sau redesign):**

| Field | Mặc định | Ý nghĩa |
|---|---|---|
| ~~`btc_keyword`~~ | ~~`"btc"`~~ | **Đã xóa** — provider domain-agnostic |
| `min_gap` | `0.20` *(tăng từ 0.15)* | Ngưỡng tối thiểu cho `\|yes_price - 0.5\|` |
| `min_liquidity` | `1000.0` | Ngưỡng liquidity tối thiểu |
| `min_volume` | `5000.0` | Ngưỡng volume tối thiểu |
| `top_n` | `10` *(mới)* | Số candidates tối đa trả về |

**Công thức confidence (distance-based, không thay đổi):**

- `gap = abs(yes_price - 0.5)`
- `confidence = (gap - min_gap) / (0.5 - min_gap)` clamp về [0, 1]

**Edge cases:**

- Gamma trả `[]` hoặc không market nào pass filter → provider trả `[]` → agent trả `None`
- `yes_price < 0.5` → direction `"NO"`
- `yes_price == 0.5` → bị loại bởi `min_gap`
- `min_gap = 0` vẫn tính confidence hợp lệ

### 3.5 ArbitrageAgent (name: arbitrage) ✅ HOÀN THÀNH

Provider cần inject:

- `raw_signal_provider`

Schema input tối thiểu:

```json
{
  "market_id": "<market_id>",
  "direction": "YES|NO",
  "confidence": 0.0,
  "size": 0.0,
  "spread_pct": 0.0
}
```

Đề xuất module nguồn trong repo:

- Hiện tại chưa có module arbitrage rõ ràng.
- Có thể dùng nền có sẵn để xây provider:
  - `src/wallet_copy/signal_generator.py` (giá Polymarket)
  - `src/btc_auto/signal_engine.py` (tham chiếu market external qua OHLCV)
  - `src/execution/clob_client.py` (nếu cần quote/orderbook từ CLOB)

Provider đã tạo: `src/multi_agent/providers/arbitrage_signal_provider.py`.

### 3.6 CopycatAgent (name: copycat) ✅ HOÀN THÀNH

Provider cần inject:

- `raw_signal_provider`

Schema input tối thiểu:

```json
{
  "market_id": "<market_id>",
  "direction": "YES|NO",
  "confidence": 0.0,
  "size": 0.0,
  "wallet": "<wallet_address>"
}
```

Đề xuất module nguồn trong repo:

- Nguồn sự kiện copy trade rất rõ:
  - `src/wallet_copy/monitor.py` (`WalletActivityMonitor`)
  - Event `NewPositionEvent` gồm: `market_id`, `side`, `size_usdc`, `wallet_address`, `wallet_score`.
- Nguồn score wallet:
  - `src/wallet_copy/scorer.py`

Gợi ý map `NewPositionEvent` → raw_signal:

- `market_id` = `event.market_id`
- `direction` = `event.side`
- `size` = `event.size_usdc`
- `wallet` = `event.wallet_address`
- `confidence` = `normalize(event.wallet_score)`
- Provider đã tạo: `src/multi_agent/providers/copycat_signal_provider.py`.

## 4) Mapping nhanh provider theo từng agent

| Agent | Provider inject | Trạng thái | Provider file |
|---|---|---|---|
| `news_reader` | `market_provider` | ✅ DONE | `src/multi_agent/providers/news_market_provider.py` |
| `reader` | `context_provider` | ⏳ Chưa làm | Cần tạo mới |
| `whale_hunter` | `whale_data_provider` | ✅ DONE | `src/multi_agent/providers/whale_data_provider.py` |
| `sniper` | `raw_signal_provider` | ✅ DONE | `src/multi_agent/providers/sniper_signal_provider.py` |
| `arbitrage` | `raw_signal_provider` | ✅ DONE | `src/multi_agent/providers/arbitrage_signal_provider.py` |
| `copycat` | `raw_signal_provider` | ✅ DONE | `src/multi_agent/providers/copycat_signal_provider.py` |

## 5) Gap còn lại để runtime phát signal thật

1. ~~Inject provider thật vào `AgentOrchestrator` thay vì để None.~~ ✅ NewsAgent + WhaleAgent + SniperAgent xong.
2. ~~Thêm adapter/provider layer trong `src/multi_agent/providers/`.~~ ✅ Skeleton đã có.
3. ~~Còn 2 provider chưa implement: `copycat`, `arbitrage`.~~ ✅ DONE.
4. ~~Chưa có overlap coordinator để đảm bảo vùng quét giao nhau giữa các agent đã bật.~~ ✅ DONE.
5. ~~Wiring execution gateway cho `EnsembleVoter`.~~ ✅ DONE (2026-04-22).
6. Bổ sung integration tests với mock provider theo schema trên.

## 6) Mục tiêu implementation tiếp theo

- ~~**Phase C:** `WhaleAgent`~~ ✅ DONE (2026-04-21).
- ~~**Phase B (cũ):** `NewsAgent`~~ ✅ DONE (2026-04-21).
- ~~**Phase B:** `SniperAgent`~~ ✅ DONE (2026-04-21) — `SniperSignalProvider` (Gamma filter + distance confidence).
- ~~**Phase F:** overlap coordination (focus set + coverage gate) theo design 2026-04-21.~~ ✅ DONE.
- ~~**Phase A:** `CopycatAgent` — nguồn từ `wallet_copy/monitor.py`.~~ ✅ DONE.
- ~~**Phase C:** `ArbitrageAgent` — provider từ Gamma market pricing.~~ ✅ DONE.
- ~~**Phase D:** Wiring execution gateway cho `EnsembleVoter`.~~ ✅ DONE (2026-04-22).
- **Phase E:** `ReaderAgent` (RAG/doc pipeline) — disabled by default, làm sau cùng.
