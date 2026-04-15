# Wallet Copy-Trade Strategy — Detailed Design
**Date:** 2026-04-14  
**Status:** Design Complete — Ready for Phase 1 Implementation  
**Priority:** HIGH — Validated approach (post: 70% win rate, 7/500 wallets)

---

## 1. Overview

Monitor 500+ Polymarket wallets on-chain, score them by performance, and
copy-trade the top 7–10 wallets automatically.

**Key insight from posts:**

- Not a script — an AI agent that improves with each found wallet
- Math-driven: win rate, ROI, position sizing patterns
- 70% win rate achieved by filtering from 500 → 7 monitored wallets
- Triggered on large entries ($50k+) at any time, including 3AM

**Nền tảng dữ liệu: Dune Analytics**

Dune API là nguồn dữ liệu chính và dứt khoát của chiến lược này. Lý do:
- Truy vấn lịch sử on-chain toàn diện (Polygon), không giới hạn bởi CLOB pagination
- SQL-based aggregation cho win_rate, ROI, Sharpe trên 90 ngày trực tiếp tại source
- Không cần tự xây data pipeline phức tạp — Dune đã index toàn bộ Polymarket transactions
- CLOB `/trades` chỉ dùng làm **real-time supplement** (polling 30s cho wallets đã tracked)

---

## 2. Architecture

```
┌──────────────────────────────────────────────────────────────────┐
│                       Copy-Trade Runtime                         │
│                                                                  │
│  ┌─────────────────────────────────────────────────────────┐    │
│  │  [BOOTSTRAP / DAILY] DuneWalletScanner                  │    │
│  │  Dune API SQL → top 500 wallets (win_rate, ROI, Sharpe) │    │
│  │  → seed / refresh wallet_profiles + wallet_trades        │    │
│  └───────────────────────────┬─────────────────────────────┘    │
│                              │ scored wallet list                │
│  ┌───────────────────────────▼─────────────────────────────┐    │
│  │  WalletPerformanceScorer                                 │    │
│  │  composite score → top 7-10 → mark is_tracked = TRUE    │    │
│  └───────────────────────────┬─────────────────────────────┘    │
│                              │ tracked wallet addresses          │
│  ┌───────────────────────────▼─────────────────────────────┐    │
│  │  WalletActivityMonitor  (poll 30s — CLOB /trades)        │    │
│  │  diff detection → NewPositionEvent                       │    │
│  │       └─→ WalletTradeIngester → wallet_trades (DynamoDB) │    │
│  └───────────────────────────┬─────────────────────────────┘    │
│                              │ NewPositionEvent                  │
│  ┌───────────────────────────▼─────────────────────────────┐    │
│  │  CopySignalGenerator                                     │    │
│  │  validate: liquidity, dedup, anti-frontrun, TTR          │    │
│  └───────────────────────────┬─────────────────────────────┘    │
│                              │ validated signal                  │
│  ┌───────────────────────────▼─────────────────────────────┐    │
│  │  CopyTradeDecisionEngine                                 │    │
│  │  copy_ratio sizing → BTCExecutor.place_order()           │    │
│  └───────────────────────────┬─────────────────────────────┘    │
│                              │ Position                          │
│  ┌───────────────────────────▼─────────────────────────────┐    │
│  │  BTCExecutor (reused) + BTCSessionManager                │    │
│  │  CLOB limit order → settle / TP / unresolved queue       │    │
│  └──────────────────────────────────────────────────────────┘    │
└──────────────────────────────────────────────────────────────────┘
```

**Reuse từ codebase hiện tại:**

- `BTCExecutor` — place_order, get_position_result, get_last_skip_info
- `BTCSessionManager` — session state, on_trade_result, active_position
- `PositionTakeProfitService` + `MarketCloseExecutor` — TP engine (Nhánh C exit)
- `RiskGate` — dùng nguyên với profile `COPY_TRADE`
- `DynamoDB engine` (`get_table`, `ensure_tables_exist`) — thêm 3 tables mới

---

## 3. Data Models

**File:** `src/btc_auto/wallet_copy/models.py`

### 3.1 WalletProfile

```python
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal


@dataclass
class WalletProfile:
    address: str                        # Polygon address (checksummed EIP-55)
    display_name: str | None = None     # optional human label

    # Performance metrics (rolling 90 days) — populated by DuneWalletScanner
    win_rate: float = 0.0               # 0.0 – 1.0
    roi_90d: float = 0.0                # e.g. 0.45 = 45%
    total_trades: int = 0
    avg_position_size_usdc: float = 0.0
    sharpe_ratio: float = 0.0           # risk-adjusted return
    market_diversity: int = 0           # số markets khác nhau đã trade
    avg_hold_duration_hours: float = 0.0

    # Lifecycle
    first_seen_at: datetime = field(default_factory=datetime.utcnow)
    last_active_at: datetime = field(default_factory=datetime.utcnow)
    score: float = 0.0                  # composite score 0–100
    is_tracked: str = "FALSE"           # "TRUE" / "FALSE" — string vì DynamoDB GSI key
    is_disqualified: bool = False
    disqualify_reason: str | None = None
    data_source: Literal["dune", "clob"] = "dune"
```

### 3.2 WalletTrade (lịch sử của mỗi wallet nguồn)

```python
@dataclass
class WalletTrade:
    id: str                             # "{wallet_address}#{trade_id}"
    wallet_address: str
    market_id: str
    side: Literal["YES", "NO"]
    entry_price: float
    exit_price: float | None
    size: float                         # số token
    stake_usdc: float                   # USDC đã bỏ vào
    outcome: Literal["WIN", "LOSS", "OPEN"]
    pnl_usdc: float | None
    opened_at: datetime
    closed_at: datetime | None
    data_source: Literal["dune", "clob_api"]
```

### 3.3 CopyPosition (lệnh copy của bot chúng ta)

```python
@dataclass
class CopyPosition:
    id: str                             # "{our_order_id}"
    source_wallet: str
    source_trade_id: str
    market_id: str
    side: Literal["YES", "NO"]

    # Sizing
    source_stake_usdc: float
    our_stake_usdc: float
    copy_ratio: float                   # our_stake / source_stake

    # Execution
    order_id: str
    entry_price: float
    fill_price: float | None = None
    status: Literal["PENDING", "FILLED", "CANCELLED", "CLOSED"] = "PENDING"

    opened_at: datetime = field(default_factory=datetime.utcnow)
    closed_at: datetime | None = None
    pnl_usdc: float | None = None
```

### 3.4 NewPositionEvent (internal event — monitor → signal generator)

```python
@dataclass
class NewPositionEvent:
    wallet_address: str
    market_id: str
    token_id: str                       # YES token id trên CLOB
    side: Literal["YES", "NO"]
    size_usdc: float                    # estimate: size * entry_price
    entry_price: float
    detected_at: datetime
    wallet_score: float
```

---

## 4. Components chi tiết

### 4.1 DuneWalletScanner — Nền tảng dữ liệu

**File:** `src/btc_auto/wallet_copy/scanner.py`

**Nhiệm vụ:** Dùng Dune Analytics API để:
1. **Bootstrap lần đầu:** Seed toàn bộ `wallet_profiles` + `wallet_trades` từ 90 ngày lịch sử
2. **Daily rescan:** Refresh metrics mỗi 24h, cập nhật score, thêm wallet mới

**Dune query (wallet aggregation — 90 ngày):**

```sql
-- Query: polymarket_top_traders_90d
WITH trades AS (
    SELECT
        maker_address,
        market_id,
        outcome_index,
        amount            AS stake_usdc,
        price,
        timestamp,
        LAG(timestamp) OVER (
            PARTITION BY maker_address, market_id ORDER BY timestamp
        )                 AS prev_ts
    FROM polymarket.trades
    WHERE timestamp >= NOW() - INTERVAL '90 days'
      AND type = 'buy'
),
closed AS (
    SELECT maker_address,
           COUNT(*)                                               AS total_trades,
           ROUND(AVG(CASE WHEN pnl > 0 THEN 1.0 ELSE 0.0 END), 4) AS win_rate,
           ROUND(SUM(pnl) / NULLIF(SUM(stake_usdc), 0), 4)      AS roi_90d,
           COUNT(DISTINCT market_id)                             AS market_diversity,
           SUM(stake_usdc)                                       AS total_volume
    FROM polymarket.resolved_trades
    WHERE timestamp >= NOW() - INTERVAL '90 days'
    GROUP BY maker_address
    HAVING COUNT(*) >= 10
)
SELECT * FROM closed
ORDER BY roi_90d DESC
LIMIT 500
```

**Bootstrap flow (chạy 1 lần khi khởi tạo hệ thống):**

```python
class DuneWalletScanner:
    def __init__(self, dune_api_key: str, repo: WalletCopyRepository) -> None:
        self._dune = DuneClient(api_key=dune_api_key)
        self._repo = repo

    async def bootstrap(self) -> int:
        """
        Seed wallet_profiles + wallet_trades từ Dune.
        Chạy 1 lần khi database rỗng.
        Returns số wallets được seed.
        """
        existing = self._repo.count_wallet_profiles()
        if existing > 0:
            return 0  # đã có data, bỏ qua

        rows = await self._run_query("polymarket_top_traders_90d")
        for row in rows:
            profile = _row_to_wallet_profile(row)
            self._repo.upsert_wallet_profile(profile)
            trades = await self._fetch_wallet_trade_history(row["maker_address"])
            self._repo.bulk_insert_wallet_trades(trades)
        return len(rows)

    async def daily_rescan(self, limit: int = 500) -> list[str]:
        """
        Refresh metrics hàng ngày. Thêm wallet mới, cập nhật score cũ.
        Returns danh sách addresses đã được update.
        """
        rows = await self._run_query("polymarket_top_traders_90d", limit=limit)
        updated: list[str] = []
        for row in rows:
            profile = _row_to_wallet_profile(row)
            self._repo.upsert_wallet_profile(profile)
            updated.append(profile.address)
        return updated

    async def _fetch_wallet_trade_history(
        self, address: str, days: int = 90
    ) -> list[WalletTrade]:
        """Fetch chi tiết từng trade của một wallet qua Dune."""
        ...
```

**Real-time supplement (CLOB `/trades` — chỉ dùng cho monitor, không thay thế Dune):**

CLOB `/trades` public endpoint được dùng riêng bởi `WalletActivityMonitor` (section 4.3) để poll position diff mỗi 30s — **không** phải data source cho scoring/bootstrap.

---

### 4.2 WalletPerformanceScorer

**File:** `src/btc_auto/wallet_copy/scorer.py`

**Nhiệm vụ:** Tính composite score cho mỗi wallet từ data đã có trong DynamoDB (sau khi Dune scan), chọn top 7–10.

**Scoring formula:**

```python
def score_wallet(profile: WalletProfile) -> float:
    W_WIN_RATE    = 0.35
    W_ROI         = 0.25
    W_SHARPE      = 0.20
    W_CONSISTENCY = 0.10
    W_DIVERSITY   = 0.10

    win_score       = profile.win_rate
    roi_score       = min(profile.roi_90d / 2.0, 1.0)          # cap tại 200% ROI
    sharpe_score    = min(profile.sharpe_ratio / 3.0, 1.0)     # cap tại Sharpe=3
    consistency     = _consistency_score(profile)               # 0–1 (xem bên dưới)
    diversity_score = min(profile.market_diversity / 30, 1.0)  # cap tại 30 markets

    raw = (
        W_WIN_RATE    * win_score
        + W_ROI       * roi_score
        + W_SHARPE    * sharpe_score
        + W_CONSISTENCY * consistency
        + W_DIVERSITY * diversity_score
    )
    return round(raw * 100, 2)  # thang 0–100


def _consistency_score(profile: WalletProfile) -> float:
    """
    Tính consistency dựa trên số ngày hoạt động trong 90 ngày.
    Wallet active 60/90 ngày → score 0.67.
    """
    days_since_first = max((datetime.utcnow() - profile.first_seen_at).days, 1)
    active_ratio = min(profile.total_trades / max(days_since_first, 1) / 2, 1.0)
    return active_ratio
```

**Hard Disqualification Rules:**

```python
DISQUALIFY_RULES: list[tuple[str, Callable[[WalletProfile], bool]]] = [
    ("history_too_short", lambda p: p.total_trades < 20),
    ("inactive_30d",      lambda p: (datetime.utcnow() - p.last_active_at).days > 30),
    ("single_market",     lambda p: p.market_diversity < 3),
    ("win_rate_too_low",  lambda p: p.win_rate < 0.55),
    ("roi_negative",      lambda p: p.roi_90d < 0),
]

def check_disqualified(profile: WalletProfile) -> tuple[bool, str | None]:
    for reason, rule in DISQUALIFY_RULES:
        if rule(profile):
            return True, reason
    return False, None
```

**Top wallet selection:**

- Score >= 70 → `is_tracked = "TRUE"`
- Target 7–10 wallets tại bất kỳ thời điểm nào
- Re-rank sau mỗi `daily_rescan()`
- Nếu tracked wallet bị disqualify mid-cycle → `is_tracked = "FALSE"` ngay lập tức

---

### 4.3 WalletActivityMonitor + WalletTradeIngester

**File:** `src/btc_auto/wallet_copy/monitor.py`

**Nhiệm vụ kép:**
1. **Monitor:** Poll CLOB `/trades` mỗi 30s cho tracked wallets, detect position mới (diff)
2. **Ingester:** Ghi `WalletTrade` records vào DynamoDB để supplement Dune historical data

```python
class WalletActivityMonitor:
    POLL_INTERVAL_SEC = 30
    MIN_POSITION_SIZE_USDC = 500

    def __init__(self, repo: WalletCopyRepository, signal_queue: asyncio.Queue) -> None:
        self._repo = repo
        self._signal_queue = signal_queue
        # In-memory snapshot: address → {market_id → {"side": ..., "size": ..., "price": ...}}
        # Lý do in-memory: DynamoDB read cho 10 wallets x 30s quá tốn; snapshot nhỏ (<1KB)
        self._last_known: dict[str, dict[str, dict]] = {}

    async def run(self) -> None:
        while True:
            tracked = self._repo.get_tracked_wallets()
            tasks = [self._check_wallet(w) for w in tracked]
            results = await asyncio.gather(*tasks, return_exceptions=True)

            for result in results:
                if isinstance(result, Exception):
                    logger.warning("wallet_check_error", error=str(result))
                    continue
                for event in result:
                    await self._signal_queue.put(event)

            await asyncio.sleep(self.POLL_INTERVAL_SEC)

    async def _check_wallet(self, address: str) -> list[NewPositionEvent]:
        """
        1. Fetch current open positions từ CLOB /trades (hoặc /positions endpoint)
        2. So sánh với self._last_known[address]
        3. Positions mới (chưa có trong last_known) → emit NewPositionEvent
        4. Positions đã đóng (có trong last_known, không còn trong current) → emit ExitEvent
        5. Ghi WalletTrade records cho cả entry và exit vào DynamoDB
        """
        current = await self._fetch_open_positions(address)  # dict[market_id, PositionSnapshot]
        previous = self._last_known.get(address, {})

        new_events: list[NewPositionEvent] = []
        now = datetime.utcnow()

        # Detect entries (market mới xuất hiện)
        for market_id, snap in current.items():
            if market_id not in previous:
                size_usdc = snap["size"] * snap["price"]
                if size_usdc < self.MIN_POSITION_SIZE_USDC:
                    continue  # quá nhỏ, bỏ qua

                wallet_profile = self._repo.get_wallet_profile(address)
                event = NewPositionEvent(
                    wallet_address=address,
                    market_id=market_id,
                    token_id=snap["token_id"],
                    side=snap["side"],
                    size_usdc=size_usdc,
                    entry_price=snap["price"],
                    detected_at=now,
                    wallet_score=wallet_profile.score if wallet_profile else 70.0,
                )
                new_events.append(event)

                # Ingest vào wallet_trades ngay lập tức
                trade = WalletTrade(
                    id=f"{address}#{market_id}#{int(now.timestamp())}",
                    wallet_address=address,
                    market_id=market_id,
                    side=snap["side"],
                    entry_price=snap["price"],
                    exit_price=None,
                    size=snap["size"],
                    stake_usdc=size_usdc,
                    outcome="OPEN",
                    pnl_usdc=None,
                    opened_at=now,
                    closed_at=None,
                    data_source="clob_api",
                )
                self._repo.upsert_wallet_trade(trade)

        # Detect exits (market biến mất khỏi current)
        for market_id, prev_snap in previous.items():
            if market_id not in current:
                self._repo.close_wallet_trade(
                    wallet_address=address,
                    market_id=market_id,
                    closed_at=now,
                )
                # Emit exit event → signal_queue (handled separately)

        self._last_known[address] = current
        return new_events

    async def _fetch_open_positions(self, address: str) -> dict[str, dict]:
        """
        Dùng PositionsAPIProvider hiện có:
        GET /positions?user={address}&sizeThreshold=0.01
        Returns dict[market_id → {token_id, side, size, price}]
        """
        ...
```

---

### 4.4 CopySignalGenerator

**File:** `src/btc_auto/wallet_copy/signal_generator.py`

**Nhiệm vụ:** Validate `NewPositionEvent`, convert thành signal sẵn sàng cho decision engine.

**Interface (dùng `next_signal()`, không phải generator):**

```python
class CopySignalGenerator:
    def __init__(
        self,
        repo: WalletCopyRepository,
        market_client: PolymarketClient,
        signal_queue: asyncio.Queue,
        config: WalletCopySignalConfig,
    ) -> None:
        self._repo = repo
        self._market = market_client
        self._queue = signal_queue
        self._config = config

    async def next_signal(self) -> NewPositionEvent | None:
        """
        Lấy 1 event từ queue, chạy validation pipeline.
        Returns validated event hoặc None nếu queue rỗng / event bị reject.
        """
        try:
            event: NewPositionEvent = self._queue.get_nowait()
        except asyncio.QueueEmpty:
            return None

        market = await self._market.get_market_snapshot(event.market_id)
        if market is None:
            return None

        for check_fn in VALIDATION_PIPELINE:
            if not check_fn(event=event, market=market, repo=self._repo, config=self._config):
                logger.info("copy_signal_rejected", reason=check_fn.__name__, market_id=event.market_id)
                return None

        return event
```

**Validation pipeline (thứ tự: cheap → expensive):**

```python
VALIDATION_PIPELINE = [
    _check_market_still_active,       # market.resolve_time > now
    _check_time_to_resolution,        # (resolve_time - now) > min_hours_to_resolution
    _check_liquidity_sufficient,      # market.liquidity >= min_liquidity_usdc
    _check_not_already_in_position,   # repo: không có copy_position OPEN cùng market+side
    _check_no_recent_duplicate,       # repo: wallet không vào cùng market trong 1h qua
    _check_current_price_acceptable,  # abs(market.implied_prob - event.entry_price) <= max_drift
]


def _check_current_price_acceptable(
    event: NewPositionEvent,
    market: MarketSnapshot,
    **_,
) -> bool:
    """
    Anti-frontrun: nếu giá đã di chuyển > max_price_drift_pct kể từ lúc
    wallet vào đến lúc ta phát hiện, alpha đã bị eat — reject.
    """
    drift = abs(market.implied_prob_yes - event.entry_price)
    return drift <= MAX_PRICE_DRIFT  # default 0.05
```

---

### 4.5 CopyTradeDecisionEngine

**File:** `src/btc_auto/wallet_copy/decision.py`

**Nhiệm vụ:** Map `NewPositionEvent` → sizing → gọi `BTCExecutor.place_order()`.

**`btca_like_config` — fields bắt buộc khi khởi tạo BTCExecutor:**

```python
@dataclass
class BtcaLikeConfig:
    """
    Minimal config để khởi tạo BTCExecutor từ copy-trade context.
    Map sang BTCAutoConfig fields mà executor cần.
    """
    # CLOB credentials — lấy từ settings (cùng key với main bot)
    polymarket_host: str
    polymarket_chain_id: int
    polymarket_private_key: str
    polymarket_funder_address: str
    polymarket_api_key: str
    polymarket_api_secret: str
    polymarket_api_passphrase: str

    # Sizing constraints
    max_single_bet_usdc: float          # hard cap mỗi lệnh copy
    min_bet_usdc: float = 1.0           # floor — align với BTCExecutor

    # Execution behavior
    dry_run: bool = False               # True khi paper test
    order_type: str = "limit"           # dùng limit order như main bot
    tick_size_default: float = 0.01

    # DynamoDB prefix riêng để isolate với main bot
    dynamodb_table_prefix: str = "copy-trade"
```

**Sizing — copy_ratio mode:**

```python
def compute_copy_stake(
    source_stake: float,
    our_bankroll: float,
    wallet_score: float,
    config: BtcaLikeConfig,
) -> float:
    """
    Copy ratio tỉ lệ tuyến tính với wallet score trong [70, 100].
    score=70  → copy_ratio = BASE_COPY_RATIO = 5%
    score=100 → copy_ratio = MAX_COPY_RATIO  = 15%
    """
    BASE_COPY_RATIO = 0.05
    MAX_COPY_RATIO  = 0.15

    normalized = min(max((wallet_score - 70.0) / 30.0, 0.0), 1.0)
    copy_ratio  = BASE_COPY_RATIO + normalized * (MAX_COPY_RATIO - BASE_COPY_RATIO)

    raw_stake = source_stake * copy_ratio
    capped    = min(raw_stake, config.max_single_bet_usdc, our_bankroll)
    return max(config.min_bet_usdc, capped)  # align floor với BTCExecutor
```

**Entry flow chuẩn — gọi BTCExecutor:**

```python
class CopyTradeDecisionEngine:
    async def decide_and_execute(
        self,
        event: NewPositionEvent,
        session: SessionState,
        bankroll: float,
    ) -> Position | None:
        stake = compute_copy_stake(
            source_stake=event.size_usdc,
            our_bankroll=bankroll,
            wallet_score=event.wallet_score,
            config=self._config,
        )

        # Tạo synthetic signal/market objects mà BTCExecutor cần
        synthetic_market = _event_to_market_candidate(event)
        synthetic_signal = _make_copy_signal(event, stake)

        position = await self._executor.place_order(
            market=synthetic_market,
            signal=synthetic_signal,
            sizing_mode="percent",       # stake đã được tính sẵn
            session=session,
        )

        if position is None:
            skip_info = self._executor.get_last_skip_info()
            logger.info("copy_trade_skipped", skip_info=skip_info, market_id=event.market_id)

        return position
```

---

### 4.6 Exit Strategy

Copy-trade dùng **cùng pipeline exit** với `BTCAutoRuntime` — không tự tạo exit logic riêng.

**Nhánh A — Resolve-time settlement (mặc định):**

```python
async def _handle_active_position_exit(self, session: SessionState) -> None:
    """
    Gọi mỗi tick khi session.active_position is not None.
    Mirror chính xác BTCAutoRuntimeMixin._tick() resolve path.
    """
    pos = session.active_position
    closes_at = pos["closes_at"]

    if datetime.utcnow() < closes_at:
        return  # chưa đến resolve time, chờ tiếp

    pnl = await self._executor.get_position_result(pos)

    if pnl is None:
        # Market chưa settle — kiểm tra grace period
        grace_sec = self._config.unresolved_grace_sec  # default 3600
        if (datetime.utcnow() - closes_at).total_seconds() >= grace_sec:
            # Defer vào unresolved queue, unlock session để có thể vào lệnh mới
            self._repo.add_to_unresolved_queue(pos)
            self._session_manager.clear_active_position()
        return  # chờ thêm

    # Resolved — hạch toán PnL
    self._session_manager.on_trade_result(pnl)
    self._repo.close_copy_position(order_id=pos["order_id"], pnl_usdc=pnl)
    self._session_manager.clear_active_position()
    logger.info("copy_position_closed", pnl_usdc=pnl, market_id=pos["market_id"])
```

**Nhánh B — Unresolved reconciliation (bắt buộc mỗi tick):**

```python
async def _reconcile_unresolved_positions(self) -> None:
    """
    Retry get_position_result() cho mỗi position trong unresolved queue.
    Khi resolve được thì hạch toán và remove khỏi queue.
    """
    deferred = self._repo.get_unresolved_positions()
    for pos in deferred:
        pnl = await self._executor.get_position_result(pos)
        if pnl is not None:
            self._session_manager.on_trade_result(pnl)
            self._repo.close_copy_position(order_id=pos["order_id"], pnl_usdc=pnl)
            self._repo.remove_from_unresolved_queue(pos["order_id"])
```

**Nhánh C — Early close qua TP engine (tùy chọn, khuyến nghị bật):**

```
PositionTakeProfitService scan mỗi 5s
→ nếu mark_price đạt take_profit_pct (130%) hoặc stop_loss_pct (40%)
→ MarketCloseExecutor.close_position() [FOK → IOC fallback → chunked IOC]
→ _btca_tp_settle_active_position()
   = on_trade_result() + close_copy_position() + clear_active_position()
```

**Quy tắc exit:**
1. Wallet nguồn đóng lệnh = tín hiệu tham khảo, **không** bypass pipeline exit chuẩn
2. `BTCSessionManager.on_trade_result()` luôn là bước cuối để hạch toán
3. Unresolved queue là bắt buộc — tránh kẹt `active_position` vô thời hạn
4. TP engine dùng chung `MarketCloseExecutor` với main bot để đảm bảo behavior nhất quán

---

## 5. WalletCopyRuntime — Integration

**File:** `src/btc_auto/wallet_copy/runtime.py`

```python
class WalletCopyRuntime:
    """
    Chạy song song với BTCAutoRuntime.
    Bankroll riêng, DynamoDB prefix riêng (copy-trade-*).
    """

    def __init__(self, config: WalletCopyConfig) -> None:
        self._config = config
        self._signal_queue: asyncio.Queue[NewPositionEvent] = asyncio.Queue()

        # Data layer
        self._repo = WalletCopyRepository(prefix=config.dynamodb_table_prefix)

        # Discovery + scoring (Dune-first)
        self._scanner = DuneWalletScanner(
            dune_api_key=config.dune_api_key,
            repo=self._repo,
        )
        self._scorer = WalletPerformanceScorer()

        # Runtime pipeline
        self._monitor = WalletActivityMonitor(
            repo=self._repo,
            signal_queue=self._signal_queue,
        )
        self._signal_gen = CopySignalGenerator(
            repo=self._repo,
            market_client=PolymarketClient(),
            signal_queue=self._signal_queue,
            config=config.signal,
        )

        # Execution (reuse btc_auto mechanics)
        btca_cfg = _build_btca_like_config(config)
        self._session_manager = BTCSessionManager(table_prefix=config.dynamodb_table_prefix)
        self._executor = BTCExecutor(config=btca_cfg)
        self._decision = CopyTradeDecisionEngine(executor=self._executor, config=btca_cfg)
        self._tp_service = PositionTakeProfitService(config=btca_cfg)

    async def run(self) -> None:
        # Bootstrap lần đầu nếu DB rỗng
        seeded = await self._scanner.bootstrap()
        if seeded:
            logger.info("wallet_copy_bootstrap_complete", wallets_seeded=seeded)
            self._rescore_and_update_tracked()

        # Background tasks
        asyncio.create_task(self._daily_rescan_loop())
        asyncio.create_task(self._monitor.run())
        asyncio.create_task(self._tp_service.run())

        # Main loop
        while True:
            await self._reconcile_unresolved_positions()
            await self._process_entry_once()
            await asyncio.sleep(self._config.monitor.poll_interval_sec)

    async def _process_entry_once(self) -> None:
        state = self._session_manager.get_state()
        if state.status != "RUNNING":
            return
        if state.active_position is not None:
            await self._handle_active_position_exit(state)
            return

        event = await self._signal_gen.next_signal()
        if event is None:
            return

        bankroll = self._session_manager.get_bankroll()
        position = await self._decision.decide_and_execute(
            event=event,
            session=state,
            bankroll=bankroll,
        )
        if position is None:
            return

        self._session_manager.set_active_position(self._position_to_dict(position))
        self._repo.record_copy_position_open(event=event, position=position)
        logger.info("copy_position_opened", market_id=event.market_id, stake=position.stake_usdc)

    def _rescore_and_update_tracked(self) -> None:
        all_profiles = self._repo.list_all_wallet_profiles()
        for p in all_profiles:
            disq, reason = check_disqualified(p)
            if disq:
                p.is_disqualified = True
                p.disqualify_reason = reason
                p.is_tracked = "FALSE"
            else:
                p.score = score_wallet(p)
                p.is_tracked = "TRUE" if p.score >= 70.0 else "FALSE"
            self._repo.upsert_wallet_profile(p)

    async def _daily_rescan_loop(self) -> None:
        while True:
            await asyncio.sleep(self._config.scanner.rescan_interval_hours * 3600)
            await self._scanner.daily_rescan(limit=self._config.scanner.top_wallet_limit)
            self._rescore_and_update_tracked()
            logger.info("wallet_daily_rescan_complete")
```

---

## 6. Configuration

Thêm vào `control_config.yaml`:

```yaml
wallet_copy:
  enabled: false                        # bật sau khi paper test ổn định
  bankroll_usdc: 300
  dynamodb_table_prefix: "copy-trade"   # isolate với main bot (prefix: "btca-*")

  # Dune API — nền tảng dữ liệu
  dune_api_key: "${DUNE_API_KEY}"        # từ .env
  dune_query_id_top_traders: 12345       # ID query đã save trên dune.com

  scanner:
    top_wallet_limit: 500
    track_top_n: 10                     # số wallets monitor real-time
    rescan_interval_hours: 24
    min_score_to_track: 70.0

  monitor:
    poll_interval_sec: 30
    min_source_position_usdc: 500       # chỉ copy khi wallet vào >= $500

  signal:
    min_liquidity_usdc: 5000
    min_hours_to_resolution: 4
    max_price_drift_pct: 5              # anti-frontrun: 5%
    dedup_window_minutes: 60            # bỏ qua nếu wallet vào cùng market trong 60 phút

  sizing:
    base_copy_ratio: 0.05               # wallet score=70  → copy 5% của source stake
    max_copy_ratio: 0.15                # wallet score=100 → copy 15%
    max_single_bet_usdc: 30             # hard cap tuyệt đối mỗi lệnh

  exit:
    take_profit_pct: 130
    stop_loss_pct: 40
    unresolved_grace_sec: 3600          # 1h sau resolve time → defer vào unresolved queue
```

Thêm vào `.env.example`:

```
DUNE_API_KEY=your_dune_api_key_here
```

---

## 7. DynamoDB Tables Schema

```python
# Thêm vào src/db/models.py TABLE_DEFINITIONS

"wallet_profiles": TableDefinition(
    partition_key="address",
    sort_key="sk",          # luôn = "#PROFILE"
    gsis=[
        # is_tracked lưu dạng STRING "TRUE"/"FALSE" — DynamoDB không support boolean làm GSI key
        GSI(name="score-index", partition_key="is_tracked", sort_key="score"),
    ],
),
"wallet_trades": TableDefinition(
    partition_key="wallet_address",
    sort_key="id",          # format: "{wallet_address}#{trade_id}"
    gsis=[
        GSI(name="market-index", partition_key="market_id", sort_key="opened_at"),
    ],
),
"copy_positions": TableDefinition(
    partition_key="id",     # our_order_id
    sort_key="sk",          # luôn = "#POS"
    gsis=[
        GSI(name="wallet-index", partition_key="source_wallet", sort_key="opened_at"),
        # status lưu STRING: "PENDING"/"FILLED"/"CANCELLED"/"CLOSED"
        GSI(name="status-index", partition_key="status", sort_key="opened_at"),
    ],
),
```

**Lưu ý quan trọng cho DynamoDB:**
- Tất cả GSI partition/sort keys phải là `string (S)` — không dùng boolean, number cho key
- `is_tracked`: lưu `"TRUE"` / `"FALSE"` (string), query bằng `KeyConditionExpression`
- `score`: lưu dạng string Decimal (`Decimal("75.50")`), sort sẽ lexicographic — nếu cần sort số, pad về format `"075.50"`
- Table prefix: `copy-trade-wallet-profiles`, `copy-trade-wallet-trades`, `copy-trade-copy-positions`

---

## 8. File Structure

```
src/btc_auto/wallet_copy/
├── __init__.py
├── runtime.py              # WalletCopyRuntime — entry point, main loop
├── scanner.py              # DuneWalletScanner (Dune API bootstrap + daily rescan)
├── scorer.py               # WalletPerformanceScorer (composite score, disqualify rules)
├── monitor.py              # WalletActivityMonitor + WalletTradeIngester (CLOB poll, diff)
├── signal_generator.py     # CopySignalGenerator (validation pipeline, next_signal())
├── decision.py             # CopyTradeDecisionEngine (sizing, BTCExecutor bridge)
├── repository.py           # DynamoDB CRUD: wallet_profiles, wallet_trades, copy_positions
└── models.py               # WalletProfile, WalletTrade, CopyPosition, NewPositionEvent,
                            # BtcaLikeConfig, WalletCopyConfig
```

---

## 9. Implementation Roadmap

### Phase 1A — Data Layer (ngày 1–2)
- [ ] `models.py` — tất cả dataclasses + config models
- [ ] `repository.py` — CRUD cho 3 tables: upsert, query, bulk_insert
- [ ] Thêm TABLE_DEFINITIONS vào `src/db/models.py`
- [ ] Chạy `ensure_tables_exist()` với prefix `copy-trade`

### Phase 1B — Scanner + Scorer (ngày 2–4)
- [ ] `scanner.py` — DuneWalletScanner: bootstrap() + daily_rescan()
- [ ] Viết và save Dune query `polymarket_top_traders_90d` trên dune.com
- [ ] `scorer.py` — score_wallet() + check_disqualified() + _consistency_score()
- [ ] Unit test scorer với mock WalletProfile data
- [ ] Manual test bootstrap: chạy 1 lần, verify wallet_profiles table có data

### Phase 1C — Monitor + Signal (ngày 4–6)
- [ ] `monitor.py` — WalletActivityMonitor: _check_wallet(), diff detection, WalletTradeIngester
- [ ] `signal_generator.py` — VALIDATION_PIPELINE đầy đủ + next_signal()
- [ ] Integration test: seed 1 fake tracked wallet, simulate new position, verify event flow

### Phase 1D — Decision + Execute (ngày 6–8)
- [ ] `decision.py` — compute_copy_stake() + decide_and_execute() + BTCExecutor bridge
- [ ] `runtime.py` — kết nối toàn bộ pipeline, tất cả 3 exit branches
- [ ] Paper mode 1 tuần: `dry_run: true`, verify không có real orders

### Phase 2 — Live + Monitoring
- [ ] Bật `wallet_copy.enabled: true`, `dry_run: false`
- [ ] GUI panel: tracked wallets, copy positions, daily PnL
- [ ] Telegram alert khi copy position mở/đóng
- [ ] Auto-disqualify khi wallet score giảm mid-cycle

---

## 10. Risks & Mitigations

| Rủi ro | Mức độ | Mitigation |
|--------|--------|-----------|
| Dune API rate limit | Trung bình | Cache result 24h, chỉ query 1 lần/ngày; free tier: 10 req/ngày |
| Dune query trả kết quả chậm (async) | Trung bình | Dune API là async — poll `execution_id` mỗi 5s cho đến done |
| Wallet đột ngột tệ đi | Cao | Auto-disqualify nếu win_rate < 50% trong 2 tuần liên tiếp |
| Frontrun bị detect | Thấp | Anti-frontrun 5% drift filter ở signal validation |
| Market resolve bất ngờ trước poll | Trung bình | Unresolved queue (Nhánh B) bắt buộc mỗi tick |
| Kẹt active_position vô thời hạn | Cao | grace_sec 3600s → defer unresolved queue → unlock session |
| Over-copying 1 market | Trung bình | Dedup: max 1 copy_position OPEN per market_id |
| `last_known` mất khi restart | Thấp | Monitor re-fetch ngay lần poll đầu sau restart, không emit false diff |

---

## 11. Decision Log

| # | Quyết định | Alternatives | Lý do |
|---|-----------|-------------|-------|
| 1 | Dune API là nền tảng dứt khoát (bootstrap + daily rescan) | CLOB-only, DynamoDB-first | Dune cung cấp 90 ngày lịch sử on-chain aggregated — không thể tự build pipeline tương đương |
| 2 | CLOB `/trades` chỉ cho real-time monitor, không thay thế Dune | Dùng CLOB cho tất cả | CLOB pagination không thể aggregate 90 ngày hiệu quả |
| 3 | `is_tracked` lưu string `"TRUE"/"FALSE"` | Boolean DynamoDB attribute | DynamoDB không support boolean làm GSI partition key |
| 4 | In-memory `_last_known` cho diff detection | Đọc DynamoDB mỗi 30s | 10 wallets × 30s × DynamoDB read = 28,800 reads/ngày — không cần thiết cho snapshot nhỏ |
| 5 | WalletTradeIngester nằm trong Monitor (cùng file) | Component riêng | Tight coupling hợp lý: ingester chỉ được trigger khi Monitor detect event |
| 6 | `next_signal()` thay vì `stream()` | Async generator | Runtime gọi `_process_entry_once()` trong while loop — `next_signal()` khớp pattern này |
| 7 | Parallel runtime, bankroll riêng, DDB prefix riêng | Dùng chung với main bot | Isolation hoàn toàn: copy-trade loss không ảnh hưởng main strategy |
| 8 | Reuse `BTCExecutor` + `BTCSessionManager` | Viết executor mới | Đã battle-tested, có unresolved queue, TP engine, skip_info — không cần reinvent |
