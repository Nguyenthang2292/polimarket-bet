# Gap Analysis: 6-Step Agent Pipeline vs Current Implementation

**Date**: 2026-05-07  
**Reference design**: `src/live_trading/docs/design/2026-07-05-6-steps-agents.md`  
**Codebase analyzed**: `src/live_trading/headless.py` + related modules

---

## Step 1 - Scan ✅ ~80%

**Design**: 300+ active markets filtered by liquidity, volume, and time to resolution

**Current implementation**:

- `PolymarketClient.fetch_sports_markets()` — fetches active markets
- `filter_markets_for_live_trading()` — filters by time window, elapsed fraction, event duration
- `FastScanner` — pre-filter by price delta, volume spike, event proximity, spread compression, min liquidity
- `_candidate_is_tradable()` — checks entry price range + min liquidity floor

**Gaps**:

- Con số 300+ chưa rõ — `scan_market_limit` giới hạn số market xử lý mỗi cycle
- FastScanner chạy lightweight scan, deep enrichment vẫn bị limit bởi `market_limit`

---

## Step 2 - Research ⚠️ ~60%

**Design**: Parallel agents scrape Twitter, Reddit, RSS; NLP sentiment per market; compare narrative signal against current odds

**Current implementation**:

- `EnrichmentService` → `DataGatherer` + `DualSignalExtractor`
- Data sources: **Grok** (search-grounded LLM), **Gemini** (text analysis), **SerpAPI** (web search), **PyTrends** (Google Trends)
- `DualSignalExtractor` extracts probability + confidence từ LLM responses
- Hỗ trợ API mode và headless browser mode (Grok/Gemini web clients)

**Gaps**:

- **Không có scraping Twitter/Reddit/RSS trực tiếp** — thay bằng Grok/Gemini search-grounded (gián tiếp)
- **Không có NLP sentiment module riêng** — sentiment tích hợp trong LLM prompt extraction
- **Không chạy parallel agents** — enrichment chạy sequential per market, không multi-agent concurrent
- Không có source phân biệt rõ "narrative signal vs current odds" — LLM tổng hợp cả hai

---

## Step 3 - Predict ⚠️ ~50%

**Design**: XGBoost + LLM calibrate true probability vs market price; fires only when confidence exceeds threshold

**Current implementation**:

- `ScoringEngine.compute()` — weighted combination: agreement (35%) + source quality (25%) + signal stability (25%) + liquidity (15%)
- `BayesianUpdater` — cập nhật posterior probability qua multiple evidence rounds
- Confidence gate (`confidence_threshold`) + Edge score gate (`edge_score_gate`) để filter
- EV gate + Longshot bias gate bổ sung

**Gaps**:

- **XGBoost KHÔNG integrate vào Polymarket pipeline** — XGBoost tồn tại trong `src/btc_auto/ml/` cho BTC module riêng
- Prediction hoàn toàn dựa vào **LLM extraction** (Grok/Gemini) + **Bayesian updating**
- Không có ML model calibration: model probability đến từ LLM raw output, không qua XGBoost calibration layer

---

## Step 4 - Risk ✅ ~75%

**Design**:

```
edge = p_model - p_market > 0.04
size <= kelly(f, bankroll)
exposure + bet <= max_exposure
VaR(95%) within daily limit
```

**Current implementation**:

- ✅ `ScoringEngine`: `edge = p_model - p_market >= 0.035` (3.5% gate, gần với 4%)
- ✅ `PositionSizer.compute_side_aware_kelly()` — full Kelly sizing với fraction + cap
- ✅ `RiskGate.evaluate()`: max_open_positions, daily_loss_pct cap, spread cap, min liquidity
- ✅ `evaluate_signal_api_lock()` — exposure management qua open position count
- ✅ EV gate, Longshot gate thêm vào

**Gaps**:

- **VaR(95%) không implement** — daily risk dùng `max_loss_day_pct` (percentage-based), không phải VaR thống kê
- **Exposure không dollar-weighted** — check bằng `max_open_positions` (count), không phải tổng dollar exposure
- Rule `exposure + bet <= max_exposure` chưa có explicit tính toán

---

## Step 5 - Execute ⚠️ ~70%

**Design**: Orders placed via Polymarket CLOB API on-chain; slippage monitored; auto-hedge if conditions shift pre-settlement

**Current implementation**:

- ✅ `CLOBClient` + `SignedOrderBuilder` — orders on-chain qua Polymarket CLOB API
- ✅ `TradeExecutor.execute_enter()` với `MakerExecutionManager`
- ✅ `NashEquilibriumPolicy` — maker/taker role assignment
- ✅ `PositionTakeProfitService` + `MarketCloseExecutor` — take-profit scanning
- ✅ `slippage_pct` config trong `MarketCloseExecutor`

**Gaps**:

- **Auto-hedge KHÔNG implement** — `src/hedge/` module tồn tại nhưng không integrate vào live trading pipeline
- **Slippage monitoring passive** — static config, không có real-time slippage detection hoặc abort logic
- Không có trigger để hedge khi điều kiện thị trường thay đổi pre-settlement

---

## Step 6 - Compound ❌ 0%

**Design**: 5 agents extract loss cause + prevention; save to knowledge base; future scans search past cases first

**Current implementation**: **Chưa implement gì cả**

**Gaps**:

- Không có post-trade analysis agents
- Không có knowledge base cho loss causes và patterns
- Không có feedback loop từ historical losses → future decisions
- Logging chi tiết có (`_log_signal`, structlog) nhưng chỉ write-only, không có analysis pipeline
- Không có RAG/search component để future scans query past cases

---

## Summary Table

| Step | Description | Status | Coverage |
|------|-------------|--------|----------|
| 1. Scan | 300+ markets, filter by liquidity/volume/time | ✅ Implemented | ~80% |
| 2. Research | Twitter/Reddit/RSS scraping, NLP sentiment | ⚠️ Different approach (LLM-based) | ~60% |
| 3. Predict | XGBoost + LLM calibration | ⚠️ LLM-only, no XGBoost | ~50% |
| 4. Risk | edge>0.04, Kelly, max_exposure, VaR(95%) | ✅ 3/4 rules, no VaR | ~75% |
| 5. Execute | CLOB API, slippage, auto-hedge | ⚠️ No auto-hedge | ~70% |
| 6. Compound | Loss analysis + knowledge base + RAG | ❌ Not started | 0% |

---

## Priority Gaps to Address

### High Impact

1. **Step 6 - Compound**: Hoàn toàn chưa có. Đây là differentiated feature trong design.
2. **Step 5 - Auto-hedge**: `src/hedge/` đã có logic nhưng chưa wire vào live pipeline.

### Medium Impact

1. **Step 3 - XGBoost**: Cần quyết định có integrate không, hay giữ LLM-only approach.
2. **Step 4 - VaR(95%)**: Statistical VaR thay cho percentage-based daily loss cap.

### Lower Impact

1. **Step 2 - Parallel research**: Concurrent enrichment thay vì sequential.
2. **Step 2 - Direct Twitter/Reddit**: Grok search-grounded đã cover gián tiếp.
