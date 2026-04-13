# BTC Auto Multi-Symbol Selection - Design Document

**Date:** 2026-04-11  
**Status:** Validated Design (Pre-Implementation)  
**Depends on:** `2026-04-11-btc-auto-tab-design.md`

---

## 1. Understanding Summary

| # | Hạng mục | Chi tiết |
|---|----------|----------|
| 1 | **Mục tiêu** | Mở rộng BTCA từ BTC-only sang quét nhiều crypto symbol |
| 2 | **Nguồn symbol** | Suy ra động từ Polymarket Gamma API, không hard-code danh sách market |
| 3 | **Phạm vi market** | Chỉ nhận market crypto `Up/Down` active dạng 5-minute giống BTC hiện nay |
| 4 | **Ràng buộc mapping** | Chỉ accept asset map chắc chắn sang CCXT symbol như `BTC/USDT`, `ETH/USDT`, `SOL/USDT` |
| 5 | **Session model** | Giữ nguyên `1 session / 1 active position` |
| 6 | **Selection rule** | Trong mỗi chu kỳ, chọn candidate có **signal score cao nhất** |
| 7 | **Execution** | Nếu đã có position active thì không scan symbol mới; chờ settle như hiện tại |
| 8 | **Non-goal chính** | Không triển khai multi-position hoặc nhiều symbol chạy song song thực sự |

---

## 2. Assumptions

| ID | Assumption |
|----|------------|
| A1 | Mỗi candidate symbol tương ứng với một market Polymarket 5-minute active hợp lệ tại thời điểm scan |
| A2 | Một asset có thể có nhiều market trùng loại trong cùng chu kỳ; hệ thống sẽ chọn market gần nhất đủ điều kiện và hợp lệ nhất cho asset đó |
| A3 | Gamma API question/title đủ nhất quán để parse ra asset bằng rule-based matching |
| A4 | CCXT exchange hiện tại vẫn là `binance`, quote asset mặc định là `USDT` |
| A5 | Các rule hiện tại về liquidity, close window, ratio gate, TP/SL, sizing, ML gate được giữ nguyên nếu không nêu khác |
| A6 | Nếu Polymarket trả về asset chưa có mapping deterministic sang CCXT, asset đó bị bỏ qua |
| A7 | Nếu nhiều candidate có cùng score, sẽ dùng tie-break phụ theo `closes_at` sớm hơn rồi `liquidity` cao hơn |
| A8 | Runtime chấp nhận chi phí tăng thêm do fetch OHLCV cho nhiều symbol trong mỗi chu kỳ |

---

## 3. Non-Goals

- Không mở rộng BTCA thành multi-position engine
- Không support market ngoài crypto 5-minute `Up/Down`
- Không cố suy diễn asset từ market mơ hồ hoặc event phi spot-price
- Không thêm provider market data ngoài CCXT hiện có
- Không thay đổi semantics của `BTCSessionManager` thành portfolio manager

---

## 4. Chosen Approach

**Approach A - Dynamic candidate scan + per-symbol signal ranking** được chọn.

### 4.1 Lý do chọn

| Lý do |
|-------|
| Giữ nguyên kiến trúc vận hành cốt lõi: 1 session, 1 active position, 1 execution path |
| Mức thay đổi tập trung ở discovery, candidate evaluation, và UI config tối thiểu |
| Tương thích với toàn bộ TP/SL, Dynamo persistence, executor, ML gate hiện có |
| Mở đường cho alt-crypto nhưng chưa kéo hệ thống sang multi-asset portfolio complexity |

### 4.2 Không chọn các hướng khác

| Approach | Lý do không chọn |
|----------|------------------|
| Engine pool per symbol | Refactor lớn hơn nhu cầu hiện tại, tăng state management complexity |
| Dynamic market + free-form inference | Rủi ro mapping sai asset, khó audit và khó test deterministic |

---

## 5. High-Level Design

### 5.1 Current Behavior

Hiện tại mỗi chu kỳ:

1. `BTCSignalEngine` fetch `BTC/USDT`
2. Nếu signal không neutral, `BTCMarketFinder` tìm 1 market BTC
3. Apply ratio gate
4. Execute

### 5.2 Target Behavior

Sau khi mở rộng, mỗi chu kỳ khi **không có active position**:

1. Market discovery lấy toàn bộ market crypto 5-minute active
2. Parse thành các `SymbolMarketCandidate`
3. Gom candidate theo symbol CCXT
4. Với mỗi symbol, chạy signal engine trên OHLCV tương ứng
5. Tạo danh sách `TradeOpportunity`
6. Chọn opportunity có `score` cao nhất
7. Apply ratio gate / ML gate / sizing / execution cho đúng 1 symbol đó

Nếu đang có active position:

- Không scan thêm symbol
- Giữ logic settle hiện tại

---

## 6. Architecture Changes

```text
src/
├── btc_auto/
│   ├── __init__.py
│   ├── signal_engine.py
│   ├── market_finder.py          # đổi từ BTC-only finder sang multi-symbol market discovery
│   ├── executor.py
│   ├── session_manager.py
│   └── candidate_selector.py     # mới: evaluate per-symbol signal và chọn best opportunity
│
└── gui/panels/
    └── btc_auto.py               # cập nhật label/status/config hiển thị symbol runtime
```

### 6.1 Files expected to change

- `src/btc_auto/__init__.py`
- `src/btc_auto/market_finder.py`
- `src/btc_auto/signal_engine.py`
- `src/gui/panels/btc_auto.py`
- `control_config.yaml`
- `tests/btc_auto/test_market_finder.py`
- `tests/btc_auto/test_signal_engine.py`
- `tests/gui/test_btc_auto_panel.py`

### 6.2 New file

- `src/btc_auto/candidate_selector.py`

---

## 7. Domain Model Changes

### 7.1 Existing `Market`

`Market` hiện chỉ đủ cho execution nhưng chưa mang identity của symbol.

### 7.2 Proposed Models

```python
@dataclass(slots=True)
class Market:
    market_id: str
    question: str
    yes_price: float
    no_price: float
    yes_ratio_pct: float
    liquidity: float
    closes_at: datetime
    yes_token: str | None = None
    no_token: str | None = None
    asset_code: str | None = None      # "BTC", "ETH", "SOL"
    ccxt_symbol: str | None = None     # "BTC/USDT"
```

```python
@dataclass(slots=True)
class TradeOpportunity:
    symbol: str                        # CCXT symbol
    market: Market
    signal: SignalResult
    score: int
    # ratio_pct không cần lưu riêng — truy cập qua market.yes_ratio_pct
```

> **Note:** `ratio_pct` được loại bỏ khỏi `TradeOpportunity` để tránh duplicate state. Mọi nơi cần tỷ lệ yes/no dùng `opportunity.market.yes_ratio_pct`.

### 7.3 SignalResult — field `symbol`

Event payload SIGNAL (Section 11.3) cần field `symbol`. Field này **không** đến từ `SignalResult` — nó được lấy từ `TradeOpportunity.symbol` tại thời điểm emit event trong `_tick()`. `SignalResult` không cần thêm field `symbol`; trách nhiệm biết "signal này thuộc symbol nào" thuộc về `CandidateSelector` và `_tick()`.

### 7.4 Config rename strategy

Không bắt buộc đổi tên `BTCAutoConfig` hay `BTCSignalConfig` ngay lập tức.

**Quyết định:** giữ tên class hiện có để giảm blast radius, nhưng semantics của `signal.symbol` đổi từ:

- `symbol giao dịch cố định`

thành:

- `fallback/default symbol`

Trong runtime multi-symbol, field này không còn là candidate duy nhất. Nó chủ yếu dùng cho:

- fallback / backward compatibility
- ML backtester default
- UI default display khi chưa scan được market nào

---

## 8. Multi-Symbol Market Discovery

### 8.1 Responsibility

`BTCMarketFinder` sẽ được nâng cấp từ:

- `find_active_market() -> Market | None`

thành thêm:

- `find_active_markets() -> list[Market]` — trả **raw list trước dedup**: toàn bộ market pass parse/validate, có thể nhiều market cùng symbol
- `find_symbol_candidates() -> list[Market]` — trả **list sau dedup**: tối đa 1 market đại diện / 1 symbol, sẵn sàng để `CandidateSelector` dùng

Phân tách này cho phép test parse/validate độc lập với dedup logic, và giúp observability log số market raw vs. số symbol thực sự được đánh giá.

`_tick()` chỉ gọi `find_symbol_candidates()`. `find_active_markets()` dùng nội bộ hoặc cho test.

Method `find_active_market()` giữ lại cho backward compatibility, gọi vào `find_symbol_candidates()` lọc theo default symbol.

### 8.2 Discovery Flow

```text
GET /markets?active=true&closed=false&limit=500
    -> filter market active
    -> parse question/title
    -> detect 5-minute crypto Up/Down format
    -> resolve asset_code (reject nếu ambiguous hoặc không map được)
    -> resolve ccxt_symbol
    -> validate close window / liquidity / outcomes / tokens
    -> [find_active_markets()] return normalized Market objects (raw, pre-dedup)
    -> [find_symbol_candidates()] dedup: chọn 1 market đại diện / symbol
    -> return deduplicated list
```

### 8.3 Market Pattern Rules

Một market được coi là candidate nếu thỏa:

- question/title chứa asset crypto xác định được
- chứa pattern `up/down`
- chứa pattern `5 minute`, `5-minute`, hoặc `5min`
- còn đủ thời gian vào lệnh
- có 2 outcome hợp lệ
- liquidity đạt ngưỡng

### 8.4 Deterministic Asset Mapping

Asset parsing sẽ dùng một map nội bộ kiểu:

```python
ASSET_ALIASES = {
    "BTC": ["bitcoin", "btc"],
    "ETH": ["ethereum", "eth"],
    "SOL": ["solana", "sol"],
    "XRP": ["ripple", "xrp"],
    "DOGE": ["dogecoin", "doge"],
}

CCXT_SYMBOL_MAP = {
    "BTC": "BTC/USDT",
    "ETH": "ETH/USDT",
    "SOL": "SOL/USDT",
    "XRP": "XRP/USDT",
    "DOGE": "DOGE/USDT",
}
```

**Rule:** chỉ khi resolve được đúng một asset duy nhất mới accept market.

### 8.5 Ambiguity Handling

Reject market nếu:

- question match nhiều asset alias khác nhau
- không match asset nào
- là market tổng quát kiểu “crypto market” nhưng không chỉ ra 1 coin cụ thể
- là market event nhưng không phản ánh giá spot `Up/Down 5-minute`

### 8.6 De-dup per Symbol

Một symbol có thể có nhiều market hợp lệ cùng lúc.

**Rule chọn market đại diện cho symbol:**

1. `closes_at` sớm nhất nhưng vẫn >= `config.market_selection.close_window_min_sec` (default 90s)
2. nếu bằng nhau, `liquidity` cao hơn
3. nếu vẫn bằng nhau, `market_id` lexical order để deterministic

> **Không hardcode** ngưỡng 90s trong dedup logic — luôn đọc từ `config.market_selection.close_window_min_sec`.

Kết quả cuối của discovery là tối đa 1 market / 1 symbol / 1 chu kỳ.

---

## 9. Candidate Evaluation and Ranking

### 9.1 New Component: `candidate_selector.py`

`candidate_selector.py` chịu trách nhiệm:

- nhận list market candidate từ `market_finder`
- chạy signal cho từng `ccxt_symbol`
- bỏ các signal `NEUTRAL`
- tạo `TradeOpportunity`
- chọn best opportunity

### 9.2 Public Interface

```python
class CandidateSelector:
    def __init__(
        self,
        config: BTCAutoConfig,
        signal_engine_factory: Callable[[str], BTCSignalEngine],
    ) -> None: ...

    async def select_best_opportunity(
        self,
        markets: list[Market],
    ) -> TradeOpportunity | None:
        ...
```

### 9.3 Signal Evaluation Rule

`select_best_opportunity()` duyệt từng market candidate theo vòng lặp. Partial failure được xử lý tại đây:

Với mỗi market candidate:

1. Lấy `market.ccxt_symbol`
2. Tạo signal engine bound với symbol đó
3. Fetch OHLCV cho symbol — nếu lỗi: log warning, **bỏ qua symbol này**, tiếp tục symbol tiếp theo
4. Tính `SignalResult`
5. Nếu `direction == NEUTRAL` -> loại, tiếp tục
6. Nếu pass -> tạo `TradeOpportunity(symbol=market.ccxt_symbol, market=market, signal=result, score=result.score)`

Nếu toàn bộ vòng lặp không tạo được `TradeOpportunity` nào -> trả `None` -> `_tick()` skip chu kỳ.

### 9.4 Ranking Rule

Sort descending theo:

1. `signal.score`
2. `market.closes_at` sớm hơn
3. `market.liquidity` cao hơn
4. `symbol` lexical order

**Primary rule** vẫn là score cao nhất theo đúng yêu cầu người dùng.

### 9.5 Ratio Gate Timing

**Decision:** ratio gate chỉ áp **sau khi** best opportunity đã được chọn.

Lý do:

- đúng với behavior hiện tại
- tránh loại market sớm khi chưa biết có phải best score hay không
- giảm complexity khi ranking

Behavior:

- nếu best opportunity fail ratio gate -> skip toàn chu kỳ
- không fallback sang symbol đứng thứ 2 trong cùng chu kỳ

Điều này giữ logic đơn giản và nhất quán với “chọn symbol có score cao nhất trước”.

---

## 10. Signal Engine Changes

### 10.1 Current Constraint

`BTCSignalEngine` đang đọc symbol từ `config.signal.symbol`.

### 10.2 Proposed Change

Cho phép inject symbol override theo từng lần khởi tạo:

```python
class BTCSignalEngine:
    def __init__(
        self,
        config: BTCAutoConfig,
        exchange_factory: Callable[[str], Any] | None = None,
        ml_signal_engine: Any | None = None,
        symbol_override: str | None = None,
    ) -> None:
        self._symbol = symbol_override or config.signal.symbol
```

Sau đó `_fetch_ohlcv()` dùng `self._symbol` thay vì đọc cứng từ config.

### 10.3 ML Compatibility

ML stack vẫn hoạt động theo symbol hiện tại được inject.

**Assumption:** mô hình hiện tại có thể dùng chung cross-symbol trong pha đầu, vì feature là normalized technical indicators chứ không phụ thuộc tuyệt đối vào price scale.

**Risk:** accuracy có thể khác nhau theo asset — BTC-heavy training data có thể làm skewed signal cho ETH/SOL.

**Mitigation hiện tại — ML gate metric logging (bắt buộc từ Phase 2):**

Log structured mỗi khi ML gate được áp:

```text
[BTCA][ML] symbol=ETH/USDT ml_gate=PASS  ml_score=0.73 direction=UP
[BTCA][ML] symbol=SOL/USDT ml_gate=BLOCK ml_score=0.41 direction=UP
[BTCA][ML] symbol=BTC/USDT ml_gate=SKIP  ml_enabled=false
```

Format này cho phép aggregate theo `symbol` để phát hiện bias sớm mà không cần tool phân tích phức tạp. Nếu `ml_gate=BLOCK` rate của một symbol cao bất thường so với các symbol khác → signal của model đang diverge với symbol đó.

**Mitigation path dài hạn:** nếu bias xác nhận được từ log → thêm model-per-symbol, nhưng không thuộc scope hiện tại.

---

## 11. Runtime Loop Changes

### 11.1 Current `_tick()` Path

```text
if active_position: settle
else:
    signal = get_signal(BTC)
    market = find_active_market(BTC)
    ratio gate
    place order
```

### 11.2 Proposed `_tick()` Path

```text
if active_position:
    settle
    return

markets = market_finder.find_symbol_candidates()
if not markets:
    skip "no valid market"
    return

best = candidate_selector.select_best_opportunity(markets)
if not best:
    skip "no signal candidate"
    return

emit selected symbol + score
apply ratio gate to best.market
if fail:
    skip "ratio gate rejected"
    return

place order(best.market, best.signal, ...)
set active position
```

### 11.3 Event Payload Additions

Thêm thông tin symbol vào runtime events:

```python
{
    "type": "SIGNAL",
    "symbol": "ETH/USDT",
    "direction": "UP",
    "score": 72,
    "breakdown": {...},
}

{
    "type": "ENTRY",
    "symbol": "ETH/USDT",
    "market_id": "...",
    "yes_ratio_pct": 58.4,
    "position": {...},
}

{
    "type": "SKIP",
    "message": "no signal candidate",
    "candidate_count": 4,
}
```

### 11.4 Session Persistence

Position persistence hiện có `market_id`, `outcome`, `amount`, `entry_price`.

**Proposed addition:** lưu thêm `symbol` trong `active_position` dict để UI và debug rõ asset nào đang được giữ.

---

## 12. GUI / UX Changes

### 12.1 UI Goal

Giữ UI nhẹ, không biến BTCA thành bảng multi-asset phức tạp.

### 12.2 Proposed Additions

Thêm các dòng trạng thái:

- `Selected symbol: -`
- `Candidates: 0`
- `Last scanned symbols: BTC/USDT, ETH/USDT, SOL/USDT`

### 12.3 Config Behavior

Field config `signal.symbol` hiện tại nên đổi cách hiển thị từ “Symbol” sang:

- `Default/Fallback Symbol`

Hoặc ẩn hẳn khỏi UI nếu không còn cần chỉnh bằng tay.

**Khuyến nghị:** giữ field nhưng đổi label thành:

- `Fallback Symbol`

Điều này:

- không phá backward compatibility config cũ
- vẫn hữu ích khi discovery trả rỗng hoặc cho backtester default

### 12.4 Runtime Display

Các text runtime nên hiển thị symbol:

- `Direction: UP (ETH/USDT)`
- `Market: <market_id> | Symbol: ETH/USDT`
- log: `entry placed: ETH/USDT -> <market_id>`

---

## 13. Config Strategy

### 13.1 Backward Compatibility

Config cũ vẫn hợp lệ:

```yaml
btc_auto:
  signal:
    symbol: BTC/USDT
```

### 13.2 Proposed Extension

```yaml
btc_auto:
  signal:
    ccxt_exchange: binance
    symbol: BTC/USDT              # fallback/default only
    timeframe: 1m
    candles_lookback: 50
    poll_interval_sec: 30
    score_threshold: 65
    preset_profile: trend
    weights:
      rsi: 15.0
      ema_cross: 35.0
      macd: 30.0
      volume: 5.0
      bollinger: 15.0
  market_selection:
    close_window_min_sec: 90
    close_window_max_sec: 420
    min_liquidity: 50.0
```

> **`mode` field đã bị loại bỏ.** Hiện chỉ có một selection mode (`top_signal`). Thêm config field cho một giá trị duy nhất là YAGNI — sẽ bổ sung khi có mode thứ 2 thực sự cần thiết.

### 13.3 Why add `market_selection`

Tách rule selection khỏi `entry` và `signal` để:

- rõ semantics: `signal.*` = cấu hình signal engine, `market_selection.*` = cấu hình discovery/filtering
- không nhồi magic constant (90s, 420s, 50.0) vào code
- dễ test: thay đổi window/liquidity không cần sửa code

---

## 14. Error Handling

### 14.1 Failure Cases

| Failure | Handling |
|--------|----------|
| Gamma API lỗi | Skip chu kỳ, log warning |
| Không parse được asset | Bỏ market đó |
| Không map được CCXT symbol | Bỏ market đó |
| CCXT fetch lỗi cho một symbol | Bỏ symbol đó, tiếp tục symbol khác |
| Tất cả symbol đều lỗi/neutral | Skip chu kỳ |
| Best candidate fail ratio gate | Skip chu kỳ, không fallback |
| Executor lỗi | Emit error, giữ session RUNNING trừ khi policy hiện tại dừng session |

### 14.2 Observability

Log per-cycle (discovery):

```text
[BTCA] gamma markets=37 parsed=6 symbols=4 best=ETH/USDT score=72
[BTCA] skip: no signal candidate (candidates=4, all neutral)
[BTCA] skip: ratio gate rejected (78.20%) for ETH/USDT
[BTCA] skip: no valid market (gamma returned 0 parseable markets)
```

Log per-symbol ML gate (bắt buộc từ Phase 2 khi ML gate active):

```text
[BTCA][ML] symbol=ETH/USDT ml_gate=PASS  ml_score=0.73 direction=UP
[BTCA][ML] symbol=SOL/USDT ml_gate=BLOCK ml_score=0.41 direction=UP
[BTCA][ML] symbol=BTC/USDT ml_gate=SKIP  ml_enabled=false
```

Log per-symbol CCXT failure:

```text
[BTCA] ohlcv fetch failed for XRP/USDT: timeout, skipping symbol
```

Mục đích: aggregate `ml_gate=BLOCK` theo `symbol` để phát hiện cross-symbol ML bias mà không cần tool phân tích phức tạp (xem Section 10.3).

---

## 15. Testing Strategy

### 15.1 Unit Tests - Market Finder

Thêm test cho:

- parse `ETH`, `SOL`, `XRP` từ question
- reject ambiguous market (match nhiều asset)
- reject market non-5-minute
- dedup nhiều market cùng symbol
- chọn market đúng theo `closes_at` rồi `liquidity`
- `find_active_markets()` trả raw list (pre-dedup, có thể nhiều market cùng symbol)
- `find_symbol_candidates()` trả list sau dedup (tối đa 1 market/symbol)
- dedup đọc `close_window_min_sec` từ config, không hardcode

### 15.2 Unit Tests - Signal Engine

Thêm test cho:

- `symbol_override` được dùng thay vì config symbol
- nhiều engine instance có thể cùng tồn tại với symbol khác nhau

### 15.3 Unit Tests - Candidate Selector

Tạo test mới cho:

- chọn opportunity có score cao nhất
- tie-break theo `closes_at` rồi `liquidity` rồi `symbol` lexical
- neutral bị loại, không xuất hiện trong result
- lỗi CCXT fetch một symbol không làm fail cả batch (symbol đó bị bỏ qua, các symbol khác tiếp tục)
- `TradeOpportunity` không có `ratio_pct` — verify truy cập qua `opportunity.market.yes_ratio_pct`
- ratio gate không thuộc selector (selector không gọi ratio gate)

### 15.4 GUI Tests

Thêm test cho:

- render các field hiển thị `selected symbol` / `candidate count`
- event runtime cập nhật đúng symbol lên UI
- config cũ vẫn load bình thường

### 15.5 Integration Tests

**Kịch bản 1 — Happy path:**

1. Gamma trả `BTC`, `ETH`, `SOL`
2. Signal scores: BTC=61, ETH=72, SOL=68
3. `ETH` được chọn (score cao nhất)
4. ratio gate pass
5. executor nhận market của `ETH`

**Kịch bản 2 — Ratio gate reject:**

1. best candidate score cao nhất nhưng fail ratio gate
2. runtime skip chu kỳ
3. không execute symbol đứng thứ 2

**Kịch bản 3 — Tất cả CCXT fetch fail:**

1. Gamma trả `BTC`, `ETH`, `SOL`
2. Tất cả CCXT fetch đều raise exception
3. `select_best_opportunity()` trả `None`
4. `_tick()` log `skip: no signal candidate (ccxt_errors=3)`
5. Không có order được đặt, session tiếp tục RUNNING

**Kịch bản 4 — Partial CCXT fail:**

1. Gamma trả `BTC`, `ETH`, `SOL`
2. `ETH` CCXT fetch fail, `BTC` và `SOL` thành công
3. `ETH` bị bỏ qua, ranking chỉ gồm `BTC` và `SOL`
4. Symbol có score cao hơn trong 2 cái còn lại được chọn

---

## 16. Rollout Plan

### Phase 1

- Nâng `market_finder` thành multi-symbol discovery
- Thêm model fields `asset_code`, `ccxt_symbol`
- Giữ UI tối thiểu

### Phase 2

- Thêm `candidate_selector`
- Refactor `_tick()` để chọn best opportunity

### Phase 3

- Bổ sung UI status/log
- Mở rộng test suite

### Phase 4

- Chạy regression subset:
  - `tests/btc_auto`
  - `tests/gui/test_btc_auto_panel.py`

---

## 17. Risks and Trade-offs

| Risk | Impact | Mitigation |
|------|--------|------------|
| Gamma question format thay đổi | Parse asset hỏng | Tách alias map + test fixture rõ ràng |
| Cross-symbol ML quality không đồng đều | False positive/negative | Giữ ML gate optional, log symbol-level outcomes |
| Nhiều symbol làm tăng latency mỗi chu kỳ | Miss market window | Dedup sớm, giới hạn candidate hợp lệ. **Trigger để switch sang `asyncio.gather`:** nếu sequential fetch > 50% của `close_window_min_sec` (45s với default 90s), chuyển sang concurrent fetch trong Phase 3. |
| Không fallback symbol thứ 2 khi best fail ratio | Bỏ lỡ cơ hội | Chấp nhận để giữ rule đơn giản và deterministic |

---

## 18. Final Design Summary

Thiết kế được chọn sẽ biến BTCA từ:

- BTC-only static scan

thành:

- dynamic crypto candidate scan từ Polymarket
- deterministic asset-to-CCXT mapping
- per-symbol signal evaluation
- chọn đúng **1 best opportunity theo score cao nhất**
- vẫn giữ **1 session / 1 active position**

Implementation sẽ tập trung ở discovery, selection, runtime event payload và UI status, không thay đổi triết lý session/execution hiện có.

---

## 19. Decision Log

| ID | Decision | Alternatives Considered | Why Chosen |
|----|----------|-------------------------|------------|
| D1 | Giữ `1 session / 1 active position` | Multi-position runtime | Phù hợp behavior hiện tại, ít risk |
| D2 | Chỉ xét crypto `Up/Down` active `5-minute` | Mọi market Polymarket | Giữ mapping deterministic và scope rõ |
| D3 | Chỉ accept asset map chắc chắn sang CCXT | Heuristic free-form inference | Tránh mapping sai asset |
| D4 | Chọn symbol theo `score` cao nhất | `closes_at` sớm nhất, liquidity cao nhất | Đúng yêu cầu người dùng |
| D5 | Ratio gate áp sau khi chọn best opportunity | Ratio gate trước khi ranking | Giữ flow đơn giản và sát logic hiện tại |
| D6 | Không fallback sang candidate hạng 2 nếu best fail ratio | Fallback symbol thứ 2 | Dễ lý giải, deterministic, ít branching |
| D7 | Giữ `signal.symbol` như fallback/default field | Xóa hẳn field | Backward-compatible, giảm migration effort |
| D8 | Tạo `candidate_selector.py` riêng | Nhồi logic vào panel hoặc market_finder | Tách trách nhiệm rõ ràng, testable |
| D9 | Bỏ `mode` field khỏi `market_selection` config | Giữ `mode: top_signal` reserved | YAGNI — chỉ có 1 mode, thêm khi có mode thứ 2 thực sự cần |
| D10 | ML gate logging bắt buộc từ Phase 2 | Log sau khi có vấn đề | Phát hiện cross-symbol bias sớm cần data từ ngày đầu, không thể retroactive |
| D11 | `find_active_markets()` = pre-dedup, `find_symbol_candidates()` = post-dedup | 1 method duy nhất | Tách để test parse/validate độc lập với dedup, và log raw count cho observability |
| D12 | `symbol` trong event payload lấy từ `TradeOpportunity.symbol`, không từ `SignalResult` | Thêm `symbol` vào `SignalResult` | `SignalResult` không cần biết context multi-symbol; trách nhiệm thuộc `_tick()` |
