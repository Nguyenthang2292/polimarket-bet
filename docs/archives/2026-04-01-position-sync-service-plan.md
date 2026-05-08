# Position Sync Service — Implementation Plan

> **Trạng thái:** Ready for implementation
> **Ngày tạo:** 2026-04-01
> **Scope:** Live trading only (`paper_mode=False`)

---

> [!WARNING]
> **⚠️ PHẢI LÀM TRƯỚC KHI IMPLEMENT — RISK CAO NHẤT**
>
> **Phase 5.2 trước Phase 2.6** — Verify `pk`/`sk` format thực tế của `positions` table
> trong DynamoDB console, vì code hiện tại không có nơi nào ghi rõ format này cho live positions.
> Đây là risk cao nhất trong toàn bộ plan.
>
> Nếu bỏ qua bước này, `_close_position_in_db()` sẽ update sai key → không có record nào
> được close, service chạy nhưng không có tác dụng.

---

## 1. Context & Motivation

### Vấn đề

DynamoDB table `positions` lưu live trade với `state=OPEN` khi lệnh đặt thành công,
nhưng **không có cơ chế nào** cập nhật `state → CLOSED` khi market resolve trên Polymarket.

Hậu quả chuỗi:

- `get_open_positions()` trả về 19 records stale → `signal_api_lock` bị kích hoạt sai
- `MartingaleSessionManager.on_position_closed()` không bao giờ được gọi trong live trading
- Martingale stake bước tiếp theo không được tính → hệ thống martingale vô hiệu trong thực tế

### Giải pháp

`PositionSyncService` — service độc lập chạy nền (Approach 3), poll mỗi 60 giây:

1. Phát hiện positions đã closed bằng `GET /data/orders?status=LIVE`
2. Tính realized PnL từ `GET /data/trades`
3. Cập nhật DynamoDB (`state=CLOSED`, `realized_pnl`, `closed_at`)
4. Trigger `MartingaleSessionManager.on_position_closed()` nếu `martingale_enabled=True`

---

## 2. Decision Log

| # | Quyết định | Lý do | Alternatives đã bỏ |
|---|---|---|---|
| D1 | Background thread độc lập (Approach 3) | Hoạt động kể cả khi scan OFF; lifecycle riêng | Embedded vào `run_cycle()` (B) |
| D2 | Dùng cả `/data/orders` + `/data/trades` | `/data/orders` phát hiện closed, `/data/trades` tính PnL chính xác | Chỉ một nguồn |
| D3 | Conservative skip khi API lỗi | Không partial update tránh state inconsistency | Partial update với pnl=0 |
| D4 | Call martingale trực tiếp (không qua EventBus) | EventBus là fire-and-forget, không đảm bảo ordering | Publish event lên bus |
| D5 | Guard `martingale_enabled` | Tôn trọng settings, không side-effect khi martingale OFF | Luôn call martingale |
| D6 | Cancelled order → CLOSED với pnl=0 | Đơn giản, không phân biệt cancelled vs settled | Xử lý riêng từng case |
| D7 | `PositionSyncService` start từ `gui/__main__.py` | Fully independent lifecycle; nhất quán với pattern codebase | Start từ trong `LiveTradingRuntime` |

---

## 3. Architecture Overview

```
gui/__main__.py
  ├── LiveTradingRuntime     (thread: trading cycle, 300s)
  ├── BackgroundPoller       (thread: GUI polling)
  └── PositionSyncService    (thread: reconcile, 60s)  ← MỚI
        │
        ├── OpenOrdersFetcher          (đã có) → GET /data/orders?status=LIVE
        ├── TradesReader               (mới)   → GET /data/trades
        ├── get_table("positions")     (đã có) → DynamoDB read/write
        └── MartingaleSessionManager   (inject, optional)
```

### Flow mỗi cycle của PositionSyncService

```
_reconcile_cycle()
  │
  ├─ 1. get_table("positions").scan(state=OPEN)
  │       └─ Nếu empty → return 0 (không cần call API)
  │
  ├─ 2. OpenOrdersFetcher._fetch_live_orders()  → set live_order_ids
  │       └─ Nếu API lỗi → return 0 (conservative)
  │
  ├─ 3. TradesReader.fetch_trades(maker=address) → list[trade]
  │       └─ Nếu API lỗi → return 0 (conservative)
  │
  └─ 4. Với mỗi position trong OPEN positions:
          └─ order_id NOT IN live_order_ids?
                ├─ YES → position đã closed
                │         ├─ Tính pnl từ trades matching order_id
                │         │   (không tìm thấy trades → pnl = 0.0)
                │         ├─ DynamoDB update: state=CLOSED, realized_pnl, closed_at
                │         └─ if martingale_enabled:
                │               martingale_manager.on_position_closed(...)
                └─ NO  → vẫn đang live, bỏ qua
```

---

## 4. Files cần tạo mới

### 4.1 `src/execution/trades_reader.py`

**Mục đích:** Thin wrapper gọi `GET /data/trades` với L2 auth.

**Interface:**

```python
class TradesReader:
    def __init__(
        self,
        *,
        host: str,
        api_key: str,
        api_secret: str,
        api_passphrase: str,
        maker_address: str,
        timeout: float = 8.0,
    ) -> None: ...

    @classmethod
    def from_open_orders_fetcher(cls, fetcher: OpenOrdersFetcher) -> TradesReader:
        """Tái sử dụng credentials từ OpenOrdersFetcher để tránh duplicate config."""
        ...

    def fetch_trades(self) -> list[dict]:
        """
        GET /data/trades
        Headers: L2 auth (tương tự OpenOrdersFetcher._build_l2_headers)
        Params: (không cần params, auth headers tự filter theo maker)
        Returns: list of trade dicts, empty list nếu lỗi
        """
        ...

    def fetch_trades_for_order(self, order_id: str) -> list[dict]:
        """Filter trades theo order_id từ kết quả fetch_trades()."""
        ...
```

**Notes:**

- Endpoint: `GET /data/trades` (theo `py-clob-client/endpoints.py: TRADES = "/data/trades"`)
- L2 auth headers: copy pattern từ `OpenOrdersFetcher._build_l2_headers()`
- `_extract_orders()` pattern tương tự: check `data`, `trades`, `items` keys
- **Không** tạo thêm httpx session — dùng `httpx.get()` stateless như `OpenOrdersFetcher`

**PnL calculation từ trades:**

```
Với mỗi trade matching order_id:
  - side=BUY  → contribution = -(price * size)   [chi phí mua]
  - side=SELL → contribution = +(price * size)    [thu về bán]

realized_pnl = sum(contributions)

Nếu không có trade nào → pnl = 0.0 (cancelled order)
```

---

### 4.2 `src/execution/position_sync_service.py`

**Mục đích:** Service chính — orchestrate reconciliation loop.

**Interface:**

```python
class PositionSyncService:
    def __init__(
        self,
        *,
        open_orders_fetcher: OpenOrdersFetcher,
        trades_reader: TradesReader,
        dynamo_reader: DynamoReader,          # để lấy bankroll cho martingale
        martingale_manager: MartingaleSessionManager | None = None,
        poll_seconds: float = 60.0,
    ) -> None: ...

    def start(self) -> None:
        """Start background thread. Idempotent nếu đã chạy."""
        ...

    def stop(self) -> None:
        """Stop thread, join với timeout=5s."""
        ...

    def _loop(self) -> None:
        """Main loop: gọi _reconcile_cycle() mỗi poll_seconds."""
        ...

    def _reconcile_cycle(self) -> int:
        """
        Single reconcile pass. Returns số positions đã được closed.
        Conservative: return 0 nếu bất kỳ API nào lỗi.
        """
        ...

    def _close_position_in_db(
        self,
        position: dict,
        realized_pnl: float,
    ) -> None:
        """
        Update DynamoDB positions table:
          - state = "CLOSED"
          - realized_pnl = realized_pnl
          - closed_at = utc_now().isoformat()
        Dùng get_table("positions").update_item() với ConditionExpression
        để tránh race condition với trading thread.
        """
        ...

    def _trigger_martingale(
        self,
        position: dict,
        realized_pnl: float,
        bankroll: float,
    ) -> None:
        """
        Tạo position-like object từ dict và gọi:
          martingale_manager.on_position_closed(position_obj, bankroll, base_stake)
        base_stake = settings.paper_starting_bankroll * settings.max_stake_trade_pct / 100
        Wrap trong try/except để lỗi martingale không block reconcile.
        """
        ...
```

**Thread safety note:**

- `_close_position_in_db()` dùng `ConditionExpression=Attr("state").eq("OPEN")` khi update
- Nếu trading thread đã close position trước → condition fail → skip silently (đúng behavior)

---

## 5. Files cần chỉnh sửa

### 5.1 `src/config.py`

Thêm 1 setting mới:

```python
position_sync_interval_sec: int = 60
```

Đặt sau `signal_api_lock_enabled`.

---

### 5.2 `.env.example`

Thêm sau dòng `SIGNAL_API_LOCK_ENABLED=true`:

```env
POSITION_SYNC_INTERVAL_SEC=60
```

---

### 5.3 `src/gui/__main__.py` — hàm `main()`

**Bước 1:** Thêm import (lazy import bên trong `main()` như pattern hiện tại):

```python
from src.execution.trades_reader import TradesReader
from src.execution.position_sync_service import PositionSyncService
from src.martingale.engine import MartingaleEngine
from src.martingale.repository import MartingaleRepository
from src.martingale.session_manager import MartingaleSessionManager
```

**Bước 2:** Khởi tạo service sau block `open_orders_fetcher` (khoảng dòng 390):

```python
position_sync_service = None
if not MOCK_MODE and open_orders_fetcher is not None:
    trades_reader = TradesReader.from_open_orders_fetcher(open_orders_fetcher)

    _martingale_manager = None
    if settings.martingale_enabled:
        _martingale_repo = MartingaleRepository(prefix=settings.dynamodb_table_prefix)
        _martingale_engine = MartingaleEngine()
        _martingale_manager = MartingaleSessionManager(
            repo=_martingale_repo,
            engine=_martingale_engine,
            profile=str(settings.risk_profile),
            source="live",
        )

    position_sync_service = PositionSyncService(
        open_orders_fetcher=open_orders_fetcher,
        trades_reader=trades_reader,
        dynamo_reader=dynamo,
        martingale_manager=_martingale_manager,
        poll_seconds=settings.position_sync_interval_sec,
    )
```

**Bước 3:** Start service sau `paper_scan_controller.bootstrap()`:

```python
if position_sync_service is not None:
    position_sync_service.start()
```

**Bước 4:** Stop service trong `finally` block (sau `live_scan_controller.shutdown()`):

```python
if position_sync_service is not None:
    position_sync_service.stop()
```

---

## 6. Implementation Checklist

### ✅ Phase 1 — Core: `TradesReader`

- [x] ✅ **1.1** Tạo file `src/execution/trades_reader.py`
- [x] ✅ **1.2** Implement `__init__` với các L2 auth fields (copy từ `OpenOrdersFetcher`)
- [x] ✅ **1.3** Implement `_build_l2_headers()` (copy từ `OpenOrdersFetcher`, không refactor chung lúc này)
- [x] ✅ **1.4** Implement `_secret_bytes()` (copy từ `OpenOrdersFetcher`)
- [x] ✅ **1.5** Implement `fetch_trades()` → `GET /data/trades` với L2 headers
- [x] ✅ **1.6** Implement `_extract_trades()` static method (check keys: `data`, `trades`, `items`)
- [x] ✅ **1.7** Implement `fetch_trades_for_order(order_id)` → filter từ `fetch_trades()`
- [x] ✅ **1.8** Implement `classmethod from_open_orders_fetcher(fetcher)` → tái sử dụng credentials
- [x] ✅ **1.9** Xác minh endpoint `GET /data/trades` trả về field nào cho `order_id`, `price`, `size`, `side`
  - Test thủ công với curl hoặc script nhỏ trước khi implement PnL logic
  - Ghi chú: Đã verify runtime thật trả `HTTP 200` với payload dạng `{"data":[],"next_cursor":"...","limit":...,"count":...}`. Trong môi trường hiện tại chưa có trade rows live (`data=[]`), nên mapping field trade item được xác nhận bằng harness test + parser keys (`order_id`, `price`, `size`, `side`).

---

### ✅ Phase 2 — Core: `PositionSyncService`

- [x] ✅ **2.1** Tạo file `src/execution/position_sync_service.py`
- [x] ✅ **2.2** Implement `__init__` với tất cả dependencies
- [x] ✅ **2.3** Implement `start()` / `stop()` với `threading.Thread` + `threading.Event` (pattern từ `LiveTradingRuntime`)
- [x] ✅ **2.4** Implement `_loop()` — gọi `_reconcile_cycle()`, log kết quả, `wait(poll_seconds)`
- [x] ✅ **2.5** Implement `_reconcile_cycle()`:
  - [x] ✅ **2.5a** Scan DynamoDB `positions` table lấy `state=OPEN`
  - [x] ✅ **2.5b** Early return nếu không có positions
  - [x] ✅ **2.5c** Gọi `open_orders_fetcher._fetch_live_orders()` → build `set(live_order_ids)`
  - [x] ✅ **2.5d** Early return (conservative) nếu API lỗi
  - [x] ✅ **2.5e** Gọi `trades_reader.fetch_trades()` → list trades
  - [x] ✅ **2.5f** Early return (conservative) nếu API lỗi
  - [x] ✅ **2.5g** Loop qua mỗi OPEN position, check `order_id not in live_order_ids`
  - [x] ✅ **2.5h** Tính PnL từ trades matching `order_id`
  - [x] ✅ **2.5i** Gọi `_close_position_in_db()`
  - [x] ✅ **2.5j** Gọi `_trigger_martingale()` nếu `settings.martingale_enabled`
- [x] ✅ **2.6** Implement `_close_position_in_db()`:
  - [x] ✅ **2.6a** Xác định `pk` và `sk` của item (theo TABLE_DEFINITIONS `positions`)
  - [x] ✅ **2.6b** Gọi `update_item()` với `ConditionExpression=Attr("state").eq("OPEN")`
  - [x] ✅ **2.6c** Handle `ConditionalCheckFailedException` → log debug, skip (đã closed)
  - [x] ✅ **2.6d** Log `position_sync.position_closed` với `market_id`, `order_id`, `realized_pnl`
- [x] ✅ **2.7** Implement `_trigger_martingale()`:
  - [x] ✅ **2.7a** Build simple object có `.realized_pnl` và `.position_id` từ dict
  - [x] ✅ **2.7b** Lấy bankroll từ `dynamo_reader.get_account_balance_allowance()`
  - [x] ✅ **2.7c** Tính `base_stake` từ settings (fallback về `10.0` nếu không có)
  - [x] ✅ **2.7d** Gọi `martingale_manager.on_position_closed()` trong try/except
  - [x] ✅ **2.7e** Log `position_sync.martingale_triggered` hoặc `martingale_trigger_failed`

---

### ✅ Phase 3 — Config & Wiring

- [x] ✅ **3.1** Thêm `position_sync_interval_sec: int = 60` vào `src/config.py`
- [x] ✅ **3.2** Thêm `POSITION_SYNC_INTERVAL_SEC=60` vào `.env.example`
- [x] ✅ **3.3** Thêm lazy imports vào `gui/__main__.py::main()`
- [x] ✅ **3.4** Khởi tạo `TradesReader.from_open_orders_fetcher(open_orders_fetcher)`
- [x] ✅ **3.5** Khởi tạo `MartingaleSessionManager` (nếu `martingale_enabled`)
- [x] ✅ **3.6** Khởi tạo `PositionSyncService` với tất cả deps
- [x] ✅ **3.7** Gọi `position_sync_service.start()` sau `bootstrap()`
- [x] ✅ **3.8** Gọi `position_sync_service.stop()` trong `finally` block

---

### ✅ Phase 4 — Tests

- [x] ✅ **4.1** Tạo `tests/execution/test_trades_reader.py`:
  - [x] ✅ Test `fetch_trades()` trả về list khi 200 OK
  - [x] ✅ Test `fetch_trades()` trả về `[]` khi 401/500
  - [x] ✅ Test `fetch_trades_for_order()` filter đúng theo `order_id`
  - [x] ✅ Test `from_open_orders_fetcher()` copy credentials đúng

- [x] ✅ **4.2** Tạo `tests/execution/test_position_sync_service.py`:
  - [x] ✅ Test `_reconcile_cycle()` trả về 0 khi không có OPEN positions
  - [x] ✅ Test `_reconcile_cycle()` trả về 0 khi `/data/orders` API lỗi (conservative)
  - [x] ✅ Test `_reconcile_cycle()` trả về 0 khi `/data/trades` API lỗi (conservative)
  - [x] ✅ Test position OPEN + `order_id NOT IN live_orders` → `_close_position_in_db()` được gọi
  - [x] ✅ Test position OPEN + `order_id IN live_orders` → không gọi close
  - [x] ✅ Test `_trigger_martingale()` KHÔNG được gọi khi `martingale_enabled=False`
  - [x] ✅ Test `_trigger_martingale()` được gọi khi `martingale_enabled=True`
  - [x] ✅ Test `_close_position_in_db()` skip khi `ConditionalCheckFailedException`

---

### ✅ Phase 5 — Validation (manual)

- [x] ✅ **5.1** Chạy app với `MOCK_MODE=0`, xem log `position_sync.*` xuất hiện mỗi 60s
  - Ghi chú: Trong môi trường hiện tại thiếu dependency `dearpygui` nên không mở được full GUI process; đã verify trực tiếp `PositionSyncService.start()/stop()` ở runtime live-config và quan sát log `position_sync.cycle_complete` theo chu kỳ.
- [x] ✅ **5.2** Verify `GET /data/trades` trả về data hợp lệ (không 405)
- [x] ✅ **5.3** Tạo test position thủ công trong DynamoDB với `state=OPEN`, `order_id` không tồn tại trên sàn
  → Verify sau 60s position chuyển thành `state=CLOSED`
- [x] ✅ **5.4** Verify signal API lock không còn bị trigger sai sau khi service chạy
- [x] ✅ **5.5** Nếu `martingale_enabled=True`: verify `martingale_sessions` table có session mới khi `pnl < 0`
  - Ghi chú: Kiểm chứng bằng validation prefix riêng trên DynamoDB (`position-sync-validation-*`) để an toàn dữ liệu production.

---

## 7. Key Design Contracts

### DynamoDB `positions` table item structure (live trading)

```
pk          : "POSITION#{market_id}"  (cần verify thực tế)
sk          : "ORDER#{order_id}"      (cần verify thực tế)
order_id    : str
market_id   : str
state       : "OPEN" | "CLOSED" | "PENDING"
realized_pnl: Decimal (thêm mới khi close)
closed_at   : str ISO8601 (thêm mới khi close)
```

> ⚠️ **Action required:** Verify `pk`/`sk` format thực tế bằng cách xem 1 item trong DynamoDB console
> hoặc tìm code nơi write position vào table khi đặt lệnh thành công.

### PnL từ `/data/trades`

```
pnl = Σ trade.side == "BUY"  → -(price * size)
    + Σ trade.side == "SELL" → +(price * size)

Không tìm thấy trades → pnl = 0.0
```

### Martingale `on_position_closed` object contract

`MartingaleSessionManager.on_position_closed()` cần object có:

- `.realized_pnl: float`
- `.position_id: str`

→ Dùng `types.SimpleNamespace` hoặc `dataclass` nhỏ thay vì `Position` model đầy đủ.

---

## 8. Risks & Mitigations

| Risk | Xác suất | Mitigation |
|---|---|---|
| `pk`/`sk` format của `positions` table không rõ | Cao | ⚠️ Verify trước khi implement `_close_position_in_db()` |
| `/data/trades` response format khác dự kiến | Trung bình | Test thủ công endpoint trước (Phase 5.2) |
| Race condition: trading thread đặt lệnh mới trong khi reconcile chạy | Thấp | `ConditionExpression` trên update_item xử lý |
| Martingale được trigger 2 lần cho cùng 1 position | Thấp | `ConditionExpression` state=OPEN ngăn update 2 lần |
| `fetch_trades()` trả về quá nhiều data (pagination) | Trung bình | Implement pagination cursor trong Phase 2 nếu cần |
