# Multi-Agent Runtime Provider Mapping

Date: 2026-04-20  
Status: Analysis from current code in src/btc_auto/multi_agent

## 1) Kết luận quan trọng (code hiện tại)

1. Framework orchestration đã hoàn chỉnh ở mức core:
   - BaseAgent loop → EventBus → EnsembleVoter → SignalStore → DynamoDB.
   - CapitalTracker và HealthMonitor đang hoạt động đúng flow.

2. Runtime mặc định chưa nối data provider cho agents:
   - Trong AgentOrchestrator, các dependency provider đều đang để None.
   - Hệ quả: phần lớn agent `evaluate()` sẽ return None ngay, không phát SignalEvent.

3. Consensus engine đã sẵn sàng:
   - Ngưỡng consensus động: `max(min_consensus, healthy_count * 0.5)`.
   - Có chống double-execute theo market (`active_consensuses`).

4. Execution layer lệnh thật chưa được wiring:
   - EnsembleVoter còn TODO cho execution gateway.

5. Config multi_agent đang bật các agent:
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

### 3.1 NewsAgent (name: news_reader)

Provider cần inject:
- `market_provider`: callable async/sync trả về list market items.

Schema input tối thiểu cho mỗi market item:
```json
{
  "id": "<market_id>",
  "question": "<market question>",
  "yes_price": 0.0,
  "end_date": "<iso datetime or text>"
}
```

Đề xuất module nguồn trong repo:
- Nguồn market: `src/btc_auto/market_finder.py`
  - `BTCMarketFinder.find_active_markets()`
  - `BTCMarketFinder.find_symbol_candidates()`
- Có thể cần adapter field:
  - `market_id` → `id`
  - `closes_at` → `end_date`
- Nguồn context/news bổ sung:
  - `src/enrichment/enrichment_service.py` (pipeline gather/extract)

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

### 3.3 WhaleAgent (name: whale_hunter)

Provider cần inject:
- `whale_data_provider`: callable async/sync trả về list whale rows.

Schema input tối thiểu cho mỗi row:
```json
{
  "market_id": "<market_id>",
  "question": "<market question>",
  "whale_count": 0,
  "yes_price": 0.0
}
```

Đề xuất module nguồn trong repo:
- Wallet/whale activity:
  - `src/btc_auto/wallet_copy/scanner.py` (DuneWalletScanner)
  - `src/btc_auto/wallet_copy/monitor.py` (WalletActivityMonitor)
- Market snapshot price/liquidity:
  - `src/btc_auto/wallet_copy/signal_generator.py`
  - `PolymarketMarketSnapshotProvider.get_market_snapshot()`

Gợi ý map:
- `whale_count`: đếm số wallet top-score cùng side trong cửa sổ thời gian ngắn.
- `yes_price`: từ `implied_prob_yes` (snapshot provider).

### 3.4 SniperAgent (name: sniper)

Provider cần inject:
- Ưu tiên `raw_signal_provider`.
- Hoặc `signal_engine` có method `compute_async()`.

Schema input tối thiểu cho raw signal:
```json
{
  "market_id": "<market_id>",
  "direction": "YES|NO",
  "confidence": 0.0,
  "size": 0.0,
  "yes_price": 0.0,
  "indicators": {
    "rsi": 0.0,
    "ema_cross": 0.0,
    "macd": 0.0,
    "volume_spike": 0.0
  }
}
```

Đề xuất module nguồn trong repo:
- Indicator/signal core:
  - `src/btc_auto/signal_engine.py` (`BTCSignalEngine.get_signal`)
- Market metadata + market_id:
  - `src/btc_auto/market_finder.py`

Gợi ý map:
- `confidence` có thể suy ra từ `score/100`.
- `size` map từ config sizing.
- `market_id`/`yes_price` lấy từ market finder snapshot.

### 3.5 ArbitrageAgent (name: arbitrage)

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
- Hiện tại KHÔNG có module scoring/arbitrage rõ ràng trong `src/btc_auto` (design có nhắc tới scoring nhưng code chưa có folder này).
- Có thể dùng nền có sẵn để xây provider:
  - `src/btc_auto/wallet_copy/signal_generator.py` (giá Polymarket)
  - `src/btc_auto/signal_engine.py` (tham chiếu market external qua OHLCV)
  - `src/execution/clob_client.py` (nếu cần quote/orderbook từ CLOB)

Khuyến nghị:
- Tạo provider mới: `src/btc_auto/multi_agent/providers/arbitrage_provider.py`.
- Truyền vào ArbitrageAgent qua `raw_signal_provider`.

### 3.6 CopycatAgent (name: copycat)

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
  - `src/btc_auto/wallet_copy/monitor.py` (WalletActivityMonitor)
  - Event `NewPositionEvent` gồm: `market_id`, `side`, `size_usdc`, `wallet_address`, `wallet_score`.
- Nguồn score wallet:
  - `src/btc_auto/wallet_copy/scorer.py`

Gợi ý map `NewPositionEvent` → raw_signal:
- `market_id` = `event.market_id`
- `direction` = `event.side`
- `size` = `event.size_usdc`
- `wallet` = `event.wallet_address`
- `confidence` = `normalize(event.wallet_score)`

## 4) Mapping nhanh provider theo từng agent

| Agent | Provider inject | Mức độ sẵn sàng trong repo |
|---|---|---|
| `news_reader` | `market_provider` | Có sẵn market_finder, cần adapter field. |
| `reader` | `context_provider` | Có nền RAG + enrichment, cần glue layer. |
| `whale_hunter` | `whale_data_provider` | Có scanner/monitor/snapshot, cần aggregate layer. |
| `sniper` | `raw_signal_provider` (hoặc `signal_engine`) | Có signal_engine, cần map thêm market_id + indicators. |
| `arbitrage` | `raw_signal_provider` | Chưa có module arbitrage rõ ràng, cần viết provider mới. |
| `copycat` | `raw_signal_provider` | Có monitor + scorer, dễ nối nhất. |

## 5) Gap cần fix để runtime phát signal thật

1. Inject provider thật vào `AgentOrchestrator._default_agent_factory` thay vì để None.
2. Thêm adapter/provider layer trong `src/btc_auto/multi_agent/providers/`.
3. Wiring execution gateway cho EnsembleVoter (hiện còn TODO).
4. Bổ sung integration tests với provider thật/mock provider gần với schema trên.

## 6) Mục tiêu implementation tiếp theo (đề xuất)

- **Phase A:** Nối CopycatAgent + SniperAgent trước (để có signal nhanh).
- **Phase B:** Nối NewsAgent + WhaleAgent.
- **Phase C:** Nối ReaderAgent (RAG/doc pipeline).
- **Phase D:** Implement Arbitrage provider và wiring execution gateway.
