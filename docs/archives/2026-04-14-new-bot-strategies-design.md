# New Polymarket Bot Strategies Design

**Date:** 2026-04-14  
**Status:** Planning — Triển khai dần theo ưu tiên  
**Source:** Inspired by multi-agent competitive trading posts

---

## Overview

Thiết kế này tổng hợp các chiến lược bot mới cho Polymarket, chia thành 3 nhóm:

- **A) Multi-Agent Framework** — Nhiều bot chạy song song, vote/cạnh tranh
- **B) New Individual Strategies** — Chiến lược độc lập mới
- **C) Copy-Trade Wallet Analysis** — Monitor top wallets, follow smart money

---

## A) Multi-Agent Competitive Framework

### Mục tiêu

Chạy nhiều bot độc lập song song, mỗi bot có system prompt riêng, logic quyết định riêng, risk management riêng. Có một **Copycat/Ensemble bot** tổng hợp tín hiệu.

### Kiến trúc

```
┌─────────────────────────────────────────────────────┐
│                  Agent Orchestrator                 │
│  (Điều phối, phân bổ vốn, theo dõi performance)     │
└──────┬──────┬──────┬──────┬──────┬──────┬───────────┘
       │      │      │      │      │      │
   [Bot1] [Bot2] [Bot3] [Bot4] [Bot5] [Copycat]
   News  Arbit  Sniper Reader Whale  Ensemble
```

### Các Agent có thể tái dụng từ codebase hiện tại

| Agent | Dùng lại từ | Cần build thêm |
|-------|------------|----------------|
| Newsreader | `enrichment/`, Grok API | RSS parser, Claude rating 1-10 |
| Arbitrage | `scoring/` | Related market graph |
| Sniper | `btc_auto/signal_engine.py` | Edge threshold filter |
| Reader | `iching/` RAG pipeline | PDF ingestion cho SEC/CBO |
| Whale Hunter | `execution/` | Dune API integration |
| Copycat/Ensemble | `btc_auto/ml/` | Vote aggregator |

### Copycat/Ensemble Logic

```python
# Chờ khi >= 3 agents đồng thuận cùng chiều
# Vào với 2x size của agent bình thường
# Shared JSON state giữa các agents

class EnsembleVoter:
    MIN_CONSENSUS = 3  # tối thiểu 3 bot đồng thuận
    CONSENSUS_MULTIPLIER = 2.0  # double size khi đồng thuận
    
    def get_consensus_signal(self, signals: dict) -> Optional[Signal]:
        # TODO: implement vote aggregation
        pass
```

### Phân bổ vốn (ví dụ $3000 tổng)

| Agent | Vốn ban đầu | Risk Profile |
|-------|------------|-------------|
| Newsreader | $300 | BALANCED |
| Arbitrage | $300 | LIGHT |
| Sniper | $300 | BALANCED |
| Reader (RAG) | $300 | LIGHT |
| Whale Hunter | $300 | BALANCED |
| Contrarian | $300 | LIGHT |
| Calendar | $300 | BALANCED |
| Sentiment | $300 | LIGHT |
| Scalper | $300 | LIGHT |
| Copycat | $300 | AGGRESSIVE |

---

## B) New Individual Strategies

### B1. Prediction Market Meta-Arbitrage

**Ý tưởng:** Tìm chênh lệch xác suất giữa Polymarket và các prediction market khác (Kalshi, Manifold).

**Logic:**

```
Nếu Polymarket: "Trump wins" = 40%
Và  Kalshi:     "Trump wins" = 60%
→ Vào YES trên Polymarket (underpriced), vào NO trên Kalshi (overpriced)
→ Lock profit bất kể kết quả
```

**Implementation:**

- Crawl odds từ Kalshi API + Manifold API mỗi 5 phút
- So sánh với Polymarket CLOB mid-price cùng event
- Vào khi spread > 10% (sau khi tính phí giao dịch)
- File: `src/btc_auto/strategies/meta_arbitrage.py` (cần tạo)

**Độ ưu tiên:** 🔴 Cao — pure arbitrage, risk rất thấp

---

### B2. Resolution Date Decay Bot

**Ý tưởng:** Prediction market càng gần ngày resolve → xác suất converge về 0% hoặc 100%. Bot tính tốc độ decay kỳ vọng vs thực tế.

**Logic:**

```
Expected decay rate = f(days_to_resolution, current_probability)
Actual decay rate   = observe từ lịch sử price
Nếu actual << expected → market "chậm" → có edge
```

**Key formula:**

```python
def calculate_decay_edge(current_prob: float, days_left: int, historical_rate: float) -> float:
    expected_rate = current_prob * (1 - current_prob) / days_left
    edge = historical_rate - expected_rate
    return edge  # dương = market underreacting
```

**Độ ưu tiên:** 🟡 Trung bình — cần backtest trước

---

### B3. Google Trends Breakout Detector

**Ý tưởng:** Khi search volume tăng đột biến >300% trong 24h nhưng Polymarket odds chưa phản ánh.

**Logic:**

```
pytrends.get_historical_interest(topic, last_24h)
→ Nếu breakout > threshold AND Polymarket price flat
→ Vào trước khi market kịp update
```

**Tái dụng:** `src/pytrends/` đã có — cần thêm:

- Correlation mapping: keyword → Polymarket market
- Breakout detection: Z-score > 3 trong rolling 7-day window
- Alert → execution pipeline

**File cần sửa:** `src/pytrends/` + `src/enrichment/`  
**Độ ưu tiên:** 🟡 Trung bình — đã có pytrends, cần integrate

---

### B4. Liquidity Sniper (Market Making)

**Ý tưởng:** Khi bid-ask spread > 5% trên market có volume lớn → đặt limit orders ở midpoint để thu spread. Không cần view về kết quả.

**Logic:**

```
Scan CLOB orderbook → tìm market có:
  - Volume > $10,000
  - Spread > 5%
  - Không có event lớn trong 24h tiếp theo
→ Post limit buy tại (bid + 1%) và limit sell tại (ask - 1%)
→ Thu spread khi cả hai được fill
```

**Rủi ro:** Inventory risk nếu chỉ một phía được fill trước event.  
**Mitigation:** Hard cancel tất cả orders 2h trước resolution date.

**File:** `src/execution/market_maker.py` (cần tạo)  
**Độ ưu tiên:** 🟢 Có thể build nhanh — dùng CLOB API sẵn có

---

### B5. Related Market Correlation Engine

**Ý tưởng:** Xây knowledge graph các market liên quan. Khi một market move mà các market liên quan chưa update → có arbitrage.

**Ví dụ graph:**

```
"Trump wins 2024" ←→ "Republicans win Senate"
                  ←→ "Trump signs tariff bill"
                  ←→ "USD/MXN > 20"
```

**Logic:**

```python
correlation_matrix = build_market_graph(markets)
for market in moved_markets:
    for correlated in correlation_matrix[market]:
        if abs(correlated.price - expected_price) > EDGE_THRESHOLD:
            enter_position(correlated)
```

**Độ ưu tiên:** 🟡 Trung bình — cần data labeling ban đầu

---

### B6. Historical Base Rate Bot

**Ý tưởng:** Dùng lịch sử để tính xác suất thực. Nếu Polymarket pricing lệch >15% so với base rate lịch sử → có edge.

**Ví dụ:**

```
"Fed tăng lãi suất khi inflation > 4%": 78% historically
Polymarket pricing: 55%
→ Gap = 23% → VÀO YES
```

**Data sources:**

- FED historical decisions (FRED API)
- Election results (Wikipedia / Ballotpedia)
- Court ruling patterns (CourtListener API)

**File:** `src/btc_auto/strategies/base_rate_bot.py` (cần tạo)  
**Độ ưu tiên:** 🟡 Trung bình — cần data pipeline

---

## C) Copy-Trade Wallet Analysis

### Mục tiêu

Monitor 500+ wallets trên Polymarket, xác định top performers (win rate > 65%, volume > $10k), copy-trade tự động.

### Kiến trúc

```
Dune API / Polygon RPC
        ↓
Wallet Screener (500+ wallets)
        ↓
Performance Scorer
  - Win rate (90 ngày)
  - ROI (90 ngày)
  - Trade frequency
  - Market diversity
        ↓
Top 7-10 wallets qualify
        ↓
Copy-Trade Executor
  - Follow khi wallet vào position > $X
  - Size = wallet_size * copy_ratio (e.g., 0.1x)
  - Follow exits tương tự
```

### Wallet Scoring Formula

```python
def score_wallet(wallet: WalletStats) -> float:
    win_rate_score = wallet.win_rate * 40       # 40% weight
    roi_score = min(wallet.roi_90d / 100, 1) * 30  # 30% weight  
    consistency_score = wallet.sharpe_ratio * 20    # 20% weight
    diversity_score = wallet.market_count / 50 * 10 # 10% weight
    return win_rate_score + roi_score + consistency_score + diversity_score
```

### Data Sources

| Source | Dùng cho | API |
|--------|---------|-----|
| Dune Analytics | Wallet history query | Dune API (đã đề cập trong post) |
| Polygon RPC | Real-time tx monitoring | `web3.py` |
| Polymarket CLOB | Verify position, current odds | `py-clob-client` (đã có) |

### Anti-patterns cần tránh

- Không copy wallet mới (<30 ngày history)
- Không copy khi market có ít hơn $5k liquidity
- Stop following wallet nếu win rate giảm dưới 50% trong 2 tuần

**File:** `src/btc_auto/strategies/wallet_copier.py` (cần tạo)  
**Độ ưu tiên:** 🔴 Cao — bài đăng thứ hai chứng minh hiệu quả (70% win rate)

---

## Prioritized Implementation Roadmap

### Phase 1 — Quick Wins (1-2 tuần)

1. **B4 Liquidity Sniper** — Tái dụng CLOB API, build nhanh, risk thấp
2. **C) Wallet Copy-Trade** — High conviction từ post thực tế, Dune API
3. **B3 Google Trends Bot** — `pytrends/` đã có

### Phase 2 — Core Strategies (2-4 tuần)

1. **B1 Meta-Arbitrage** — Cần Kalshi API integration
2. **B5 Correlation Engine** — Cần market graph labeling
3. **B6 Base Rate Bot** — Cần FRED/historical data pipeline

### Phase 3 — Full Multi-Agent (4-8 tuần)

1. **A) Ensemble Framework** — Cần tất cả agents trên chạy ổn định
2. **B2 Decay Bot** — Cần backtest framework (đã có `ml/backtester.py`)

---

## Open Questions

- [ ] Kalshi có public API không? Cần kiểm tra Terms of Service
- [ ] Dune API pricing — free tier đủ cho 500 wallets scan?
- [ ] Capital allocation: chạy cùng pool hay separate bankroll per strategy?
- [ ] Multi-agent: mỗi bot là separate process hay async coroutine trong cùng runtime?

---

## Decision Log

| # | Quyết định | Lý do |
|---|-----------|-------|
| 1 | Bắt đầu từ Phase 1 | Quick wins để validate trước khi đầu tư vào infrastructure phức tạp |
| 2 | Liquidity Sniper dùng limit orders | Market making không cần directional view, risk thấp nhất |
| 3 | Wallet copier dùng Dune API | On-chain data trust-minimized, không phụ thuộc third party |
| 4 | Ensemble cần >=3 consensus | Tránh false positives, bài đăng gốc dùng cùng threshold |
