# Polymarket CLOB API Usage — Toàn bộ dự án

> Ngày tạo: 2026-05-02  
> Dự án: `polimarket-bet`

---

## 1. Cấu hình & Biến môi trường

| File | Nội dung |
|------|----------|
| `.env` / `.env.example` | `POLYMARKET_HOST`, `POLYMARKET_CHAIN_ID`, `POLYMARKET_PRIVATE_KEY`, `POLYMARKET_FUNDER_ADDRESS`, `POLYMARKET_SIGNATURE_TYPE`, `POLYMARKET_API_KEY`, `POLYMARKET_API_SECRET`, `POLYMARKET_API_PASSPHRASE`, `POLYGON_RPC_URL` |
| `src/config.py` | Class `Settings` đọc toàn bộ config Polymarket từ `.env` qua Pydantic |
| `src/multi_agent/bootstrap.py` | Validate các env var bắt buộc của Polymarket khi khởi động |

---

## 2. Clients cốt lõi

> **⚠️ CLOB V2 (live 28/04/2026):** Order struct không còn `feeRateBps`, `nonce`, `taker`. Thay bằng `timestamp` (ms) và `builder` (bytes32). Builder attribution nay trong order struct, không phải HMAC headers. SDK: `py-clob-client-v2>=0.1.0` (`py_clob_client_v2`). Deadline V1 shutdown: **30/06/2026**.

| File | Class | API | Mô tả |
|------|-------|-----|-------|
| `src/ingestion/gamma_client.py` | `PolymarketGammaClient` | `gamma-api.polymarket.com` | Fetch danh sách markets với pagination, lọc theo `active_only`, `end_date_min`. Exception: `GammaAPIError` |
| `src/ingestion/polymarket_client.py` | `PolymarketClient` | `gamma-api.polymarket.com/markets`, `/sports` | Fetch & phân loại markets thể thao/esports, filter theo horizon và điều kiện live trading. Exception: `PolymarketAPIError` |
| `src/execution/clob_client.py` | `CLOBClient` | `clob.polymarket.com` | Submit/cancel orders EIP-712, get order status, heartbeat, fee rate. Hỗ trợ dry-run, idempotency key, auth level-2. Exception: `CLOBError` |
| `src/execution/order_builder.py` | `SignedOrderBuilder` | SDK `py-clob-client-v2` | Ký lệnh EIP-712 (BUY/SELL), xử lý tick size (0.1 → 0.0001), neg-risk markets |
| `src/execution/quote_resolver.py` | `PolymarketQuoteResolver` | `gamma-api.polymarket.com/markets/{id}`, `clob.polymarket.com/order-book/{token_id}` | Lấy giá thực, tính midpoint, validate price range (0.05–0.95). Exception: `QuoteResolutionError` |

---

## 3. Execution & Trading

| File | Class | Chức năng |
|------|-------|-----------|
| `src/execution/trade_executor.py` | `TradeExecutor` | Nhận `TradeDecisionEvent` → lấy quote → ký lệnh → post lên CLOB |
| `src/execution/maker_execution_manager.py` | `MakerExecutionManager` | Maker order lifecycle: post (post-only) → chờ fill → cancel & repost nếu chưa fill trong timeout |
| `src/execution/market_close_executor.py` | `MarketCloseExecutor` | Đóng vị thế với fallback: FOK → IOC → chunked IOC, progressive slippage tolerance, idempotency key |
| `src/execution/worker.py` | `ExecutionWorker` | Event loop: consume SQS → validate (IChingFilter) → resolve quote → execute trade → publish result |
| `src/hedge/execution.py` | `HedgeExecutionService` | Thực thi lệnh hedge 2-leg, cap slippage, publish lên event bus |

---

## 4. Ingestion & Market Discovery

| File | Chức năng |
|------|-----------|
| `src/ingestion/worker.py` | `run_ingestion_cycle()` — quét market theo chu kỳ qua `PolymarketClient.fetch_sports_markets()`, publish `MarketCandidateEvent` lên SQS |

---

## 5. Multi-Agent Framework

| File | Chức năng |
|------|-----------|
| `src/multi_agent/shared_market_pool.py` | `SharedMarketPool` — cache market từ Gamma API, shared giữa các agents, hỗ trợ staleness tracking & force refresh |
| `src/multi_agent/providers/news_market_provider.py` | Provider dữ liệu market cho news agent (dùng Gamma API) |
| `src/multi_agent/providers/sniper_signal_provider.py` | Provider signal sniper (dùng Gamma API) |
| `src/multi_agent/providers/arbitrage_signal_provider.py` | Provider signal arbitrage (dùng Gamma API) |
| `src/multi_agent/providers/whale_data_provider.py` | Provider dữ liệu whale (dùng Gamma API) |

---

## 6. Specialized Modules

| File | Class/Function | Chức năng |
|------|----------------|-----------|
| `src/btc_auto/market_finder.py` | `BTCMarketFinder` | Quét markets BTC/ETH/SOL/crypto qua Gamma API, parse intraday windows, map sang CCXT symbols để hedge |
| `src/btc_auto/executor.py` | — | Thực thi BTC auto-trading với CLOB orders |
| `src/paper_trading/resolver.py` | — | Paper trading quote resolver (mirror của live resolver, không submit lệnh thật) |
| `src/iching/weighted_agents/polymarket_link.py` | `PolymarketLinkMarket` | Parse Polymarket URL, extract game start/end time từ Gamma API, tính remaining time |

---

## 7. GUI & Monitoring

| File | Class | Chức năng |
|------|-------|-----------|
| `src/gui/models/open_orders_fetcher.py` | `OpenOrdersFetcher` | Fetch open orders realtime từ CLOB API để hiển thị trên GUI |

---

## 8. Live Trading Runtime

| File | Chức năng |
|------|-----------|
| `src/live_trading/runtime.py` | Full pipeline: market discovery → enrichment → decision → execution. Dùng `PolymarketClient`, `PolymarketQuoteResolver`, `CLOBClient`, `SignedOrderBuilder`. Xử lý execution cooldown, geoblocking error detection |

---

## 9. Test Files

| File | Nội dung test |
|------|--------------|
| `tests/ingestion/test_polymarket_client.py` | Mock Gamma API response, test fetch & sports tag resolution |
| `tests/execution/test_clob_client.py` | Test post/cancel order, heartbeat, dry-run mode. Mock SDK client |
| `tests/execution/test_order_builder.py` | Test signed order building (EIP-712) |

---

## 10. Dependency

| File | Package | Cung cấp |
|------|---------|----------|
| `pyproject.toml` | `py-clob-client-v2>=0.1.0` | CLOB REST V2 client (EIP-712 V2: timestamp replaces nonce, feeRateBps removed), order builder utilities. Module: `py_clob_client_v2`. |

---

## Tổng hợp theo loại API

| API | Base URL | Mục đích | Endpoints chính |
|-----|----------|----------|----------------|
| **Gamma API** | `https://gamma-api.polymarket.com` | Market discovery & metadata | `/markets`, `/sports`, `/markets/{id}` |
| **CLOB API** | `https://clob.polymarket.com` | Order management | `POST /order`, `DELETE /order`, `GET /order/{id}`, `GET /fee-rate` |
| **CLOB Order Book** | `https://clob.polymarket.com/order-book/{token_id}` | Quote / midpoint / spread | Depth calculation |

---

## Luồng dữ liệu tổng quan

```
Gamma API (/markets, /sports)
    └─► PolymarketClient / GammaClient
            └─► ingestion/worker.py  ──► SQS (MarketCandidateEvent)
            └─► SharedMarketPool     ──► Multi-Agent Providers
            └─► BTCMarketFinder      ──► BTC Auto Trading

CLOB API (order-book)
    └─► PolymarketQuoteResolver
            └─► TradeExecutor
            └─► ExecutionWorker

CLOB API (orders)
    └─► CLOBClient
            └─► TradeExecutor          (enter position)
            └─► MakerExecutionManager  (maker orders)
            └─► MarketCloseExecutor    (exit position)
            └─► HedgeExecutionService  (hedge leg)
            └─► OpenOrdersFetcher      (GUI display)
```

---

## Tổng số files tích hợp Polymarket API

| Loại | Số lượng |
|------|----------|
| Config / env | 3 |
| Core clients | 5 |
| Execution & trading | 5 |
| Ingestion | 1 |
| Multi-agent | 5 |
| Specialized modules | 4 |
| GUI / monitoring | 1 |
| Live trading runtime | 1 |
| Test files | 3 |
| **Tổng cộng** | **28 files** |
