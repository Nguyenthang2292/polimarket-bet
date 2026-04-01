# Design Document: GUI Signal Display, I-Ching Filter & Open Orders Popup

**Ngày:** 2026-04-01
**Trạng thái:** Đã xác nhận — sẵn sàng implement
**Phạm vi:** `src/gui/`, `src/live_trading/`, `src/iching/`

---

## 1. Bối cảnh

Sau khi fix lỗi `invalid signature` (POLYMARKET_SIGNATURE_TYPE và FUNDER_ADDRESS), hệ thống đặt lệnh thành công (log xác nhận `live.order_placed`). Tuy nhiên giao diện GUI vẫn không phản ánh trạng thái thực, và I-Ching filter dù được bật trên GUI nhưng không có hiệu lực thực sự trong pipeline live trading.

---

## 2. Lỗi đã xác định

---

### Bug #1 — LIVE_SIGNAL_EVENT bị drop: GUI trống dù có order

**Mức độ:** Critical
**File:** `src/gui/panels/control.py` — dòng 1009

#### Root Cause

```python
def _on_live_signal_event(self, payload: dict[str, Any] | None) -> None:
    data = self._payload_dict(payload)
    if not data:
        return
    # ↓ BUG: hard-coded filter loại bỏ toàn bộ signal từ live trading
    if str(data.get("source") or "").strip().lower() != "execution.worker":
        return
```

| Publisher | `source` được publish | Qua filter? |
|---|---|---|
| `src/execution/worker.py` (SQS-based) | `"execution.worker"` | ✅ Hiển thị |
| `src/live_trading/runtime.py` (in-process) | `"live_trading.runtime"` | ❌ Bị drop |

`LiveTradingRuntime` (được dùng trong GUI mode) publish với `source = "live_trading.runtime"` (định nghĩa tại `_LIVE_STATUS_SOURCE = "live_trading.runtime"`). Filter hiện tại chỉ cho qua `"execution.worker"` nên **100% signal từ live trading bị discard silently**.

#### Hậu quả quan sát được
- Bảng "Latest Signals" luôn hiển thị "No live signals yet"
- "Current Signal" không bao giờ cập nhật
- Session Info không có trades/wins/losses
- User không biết order đã được đặt hay chưa

#### Fix

```python
# Trước:
_ALLOWED_LIVE_SOURCES = {"execution.worker"}

# Sau — thêm source của live trading runtime:
_ALLOWED_LIVE_SOURCES = {"execution.worker", "live_trading.runtime"}

def _on_live_signal_event(self, payload: dict[str, Any] | None) -> None:
    data = self._payload_dict(payload)
    if not data:
        return
    source = str(data.get("source") or "").strip().lower()
    if source not in _ALLOWED_LIVE_SOURCES:
        return
    # ... rest unchanged
```

**Lưu ý payload:** `live_trading.runtime` có thêm các field `confidence_score`, `agreement_ratio`, `source_quality`, `grok_status` mà `execution.worker` không có. Handler hiện tại đã handle `None` values qua `_normalize_signal_record()` nên tương thích ngược.

---

### Bug #2 — I-Ching Filter không chạy trong LiveTradingRuntime

**Mức độ:** High
**Files:** `src/live_trading/runtime.py`, `src/gui/__main__.py`

#### Root Cause

`LiveTradingRuntime` **không có `iching_filter` parameter** và không gọi `iching_filter.check_candidate()` trong `run_cycle()`. Checkbox trên GUI chỉ update `settings.iching_filter_enabled` nhưng không wire vào runtime đang chạy.

**Nơi IChingFilter được dùng đúng:** `src/execution/worker.py` trong `build_default_worker()` — chỉ dùng khi chạy SQS worker mode, không phải GUI mode.

**Nơi `LiveTradingRuntime` được khởi tạo** (`src/gui/__main__.py` dòng 385):
```python
live_scan_backend = LiveTradingRuntime(
    bus=bus,
    dynamo_reader=dynamo,
    poll_seconds=settings.paper_scan_interval_sec,
    market_limit=settings.paper_scan_market_limit,
    # ← iching_filter KHÔNG được truyền vào!
)
```

**Trong `run_cycle()`** không có bất kỳ lời gọi nào đến I-Ching:
```python
async def run_cycle(self) -> None:
    ...
    for candidate in candidates:
        signal = await self._enrichment_service.enrich_only(candidate)
        decision = decision_engine.decide(...)

        if decision.action != "ENTER":
            continue

        # ← I-Ching hoàn toàn bị bỏ qua, lệnh được đặt ngay
        quote = await self._quote_resolver.resolve(decision)
        result = await self._trade_executor.execute_enter(decision, quote)
```

#### Fix — 3 thay đổi

**1. Thêm `iching_filter` vào `LiveTradingRuntime.__init__`:**

```python
from src.iching.filter import IChingFilter  # import có điều kiện

class LiveTradingRuntime:
    def __init__(
        self,
        *,
        bus: AppEventBus,
        iching_filter: Any | None = None,   # ← thêm
        ...
    ) -> None:
        ...
        self._iching_filter = iching_filter  # ← lưu lại
```

**2. Gọi filter trong `run_cycle()` trước khi đặt lệnh:**

```python
if decision.action == "ENTER" and self._iching_filter is not None:
    try:
        approved = await self._iching_filter.check_candidate(candidate.market_id)
    except Exception as exc:
        logger.error("live.iching_filter_failed", market_id=candidate.market_id, error=str(exc))
        approved = False  # fail-closed

    if not approved:
        self._publish_live_signal_event(
            decision=decision,
            result=ExecutionResultEvent(
                market_id=candidate.market_id,
                success=False,
                error_message="blocked by I-Ching filter",
            ),
            signal=signal,
            phase="BLOCKED",
            summary="blocked by I-Ching filter",
        )
        continue  # bỏ qua market này
```

**3. Wire vào `__main__.py` với điều kiện `iching_filter_enabled`:**

```python
iching_filter_instance = None
if settings.iching_filter_enabled and not MOCK_MODE:
    from src.iching.filter import IChingFilter
    from src.enrichment.gemini_text_client import GeminiTextClient

    api_key = str(settings.gemini_text_api_key).strip()
    if api_key:
        _gemini = GeminiTextClient(api_key=api_key, model=str(settings.gemini_text_model))
        iching_filter_instance = IChingFilter(llm_client=_gemini, bus=bus)

live_scan_backend = LiveTradingRuntime(
    bus=bus,
    dynamo_reader=dynamo,
    iching_filter=iching_filter_instance,   # ← truyền vào
    poll_seconds=settings.paper_scan_interval_sec,
    market_limit=settings.paper_scan_market_limit,
)
```

**Lưu ý quan trọng:** Hiện tại `IChingFilter` dùng `_NullEventBus` trong `execution/worker.py` nhưng phải dùng `bus` thật trong `LiveTradingRuntime` để `ICHING_RESULT` event được publish lên GUI.

---

## 3. Feature — Open Orders Popup

### 3.1 Tổng quan

Hai điểm trigger:

| Trigger | Popup |
|---|---|
| Nút **"📋 Open Orders"** trong Session Info | Popup danh sách tất cả orders đang mở |
| **Click dòng** trong bảng "Latest Signals" | Popup chi tiết signal + order cụ thể |

---

### 3.2 Data Source

**API endpoint:** `GET https://clob.polymarket.com/orders`

```
Params:
  maker  = <POLYMARKET_FUNDER_ADDRESS>   # Gnosis Safe: 0xd16ecbb8...
  status = live                          # chỉ lấy orders đang active

Auth headers: L2 HMAC (giống _build_l2_headers trong dynamo_reader.py)
```

**Response mẫu:**
```json
[
  {
    "id": "0x3b838...",
    "asset_id": "27576533...",
    "side": "BUY",
    "original_size": "5.0",
    "size_matched": "0.0",
    "price": "0.086",
    "status": "LIVE",
    "created_at": "2026-04-01T08:23:05Z",
    "outcome": "Yes"
  }
]
```

**Mapping market info:** Dùng `GET https://gamma-api.polymarket.com/markets?clob_token_ids=<asset_id>` để lấy `question` (tên kèo).

---

### 3.3 Popup "All Open Orders"

**Trigger:** Nút `"📋 Open Orders"` thêm vào Session Info section (cuối block Session Info).

**Layout:**

```
┌─────────────────────────────────────────────────────────────────┐
│  📋 OPEN ORDERS  [Refresh]  [✕ Close]                           │
├──────────────┬──────┬────────┬────────┬──────────┬─────┬────────┤
│ Market       │ Side │ Stake  │ Price  │ Fill %   │ Age │ Action │
├──────────────┼──────┼────────┼────────┼──────────┼─────┼────────┤
│ Brazil 2026  │ YES  │ $5.00  │ 0.086  │ 0%       │ 2m  │ Cancel │
│ England 2026 │ YES  │ $10.00 │ 0.12   │ 45%      │ 5m  │ Cancel │
├──────────────┴──────┴────────┴────────┴──────────┴─────┴────────┤
│  [🔗 Xem tất cả trên Polymarket]                                 │
└─────────────────────────────────────────────────────────────────┘
```

**Các cột:**
| Cột | Nguồn | Ghi chú |
|---|---|---|
| Market | gamma-api `question` (rút gọn 35 ký tự) | Tooltip: full question |
| Side | `outcome` field | YES/NO |
| Stake ($) | `original_size * price` | USDC |
| Price | `price` | Giá lúc đặt |
| Fill % | `size_matched / original_size * 100` | |
| Age | `now - created_at` | "2m", "1h" |
| Cancel | Nút nhỏ | Gọi `DELETE /order/{id}` |

**Nút "Xem trên Polymarket":** Mở `https://polymarket.com/profile` bằng `webbrowser.open()`.

---

### 3.4 Popup "Signal Detail" (click dòng Latest Signals)

**Trigger:** Double-click hoặc single-click dòng trong bảng "Latest Signals".

**Layout:**

```
┌─────────────────────────────────────────────────────────┐
│  📊 SIGNAL DETAIL — market_id: 558938      [✕ Close]   │
├─────────────────────────────────────────────────────────┤
│  Phase: EXECUTED | Action: ENTER | Side: YES            │
│  Confidence: 0.82 | Agreement: 0.75 | Source Q: 0.90   │
│  Profile: aggressive | Stake: $5.00                     │
├─────────────────────────────────────────────────────────┤
│  📝 Reasons:                                            │
│  • High confidence in Brazil win based on recent form   │
│  • Strong agreement across 3 sources                    │
├─────────────────────────────────────────────────────────┤
│  🔮 I-Ching:                                            │
│  Verdict: YES - NEN VAO LENH                           │
│  Nhat Than: Canh | Nguyet Lenh: Thin                   │
│  The: Hao 3 | Ung: Hao 6 | Hao dong: 3, 5             │
├─────────────────────────────────────────────────────────┤
│  ✅ Order: 0x3b838...               [🔗 Polymarket]    │
└─────────────────────────────────────────────────────────┘
```

**Data sources:**
- Signal fields: từ signal record đã lưu trong `_latest_live_signals` list
- I-Ching data: lưu kèm signal khi `ICHING_RESULT` được nhận (merge vào signal record theo `market_id`)
- Order link: `https://polymarket.com/orders` (không có deep-link per order)

---

### 3.5 Kiến trúc kỹ thuật

#### New class: `OpenOrdersFetcher`

**File mới:** `src/gui/models/open_orders_fetcher.py`

```python
class OpenOrdersFetcher:
    """Fetch open orders từ Polymarket CLOB API với L2 auth."""

    def __init__(
        self,
        host: str,
        api_key: str,
        api_secret: str,
        api_passphrase: str,
        maker_address: str,  # Gnosis Safe address
        funder_address: str,  # EOA address (dùng cho POLY_ADDRESS header)
        timeout: float = 8.0,
    ): ...

    def fetch_open_orders(self) -> list[dict]:
        """Sync fetch: GET /orders?maker=...&status=live"""
        ...

    def cancel_order(self, order_id: str) -> bool:
        """Sync cancel: DELETE /order/{id}"""
        ...

    def fetch_market_question(self, asset_id: str) -> str:
        """Lookup market question từ gamma-api (cached)."""
        ...
```

**Lưu ý auth:** `POLY_ADDRESS` header dùng EOA address (`0x869dcdf...`) như hiện tại. `maker` query param dùng Gnosis Safe address (`0xd16ecbb8...`).

#### New class: `OpenOrdersPopup`

**File mới:** `src/gui/panels/open_orders_popup.py`

```python
class OpenOrdersPopup:
    """Modal popup hiển thị open orders."""

    def __init__(self, fetcher: OpenOrdersFetcher): ...

    def show(self) -> None:
        """Tạo và hiển thị dpg.window modal."""
        ...

    def _on_cancel_order(self, order_id: str) -> None:
        """Gọi fetcher.cancel_order() và refresh."""
        ...
```

#### New class: `SignalDetailPopup`

**File mới:** `src/gui/panels/signal_detail_popup.py`

```python
class SignalDetailPopup:
    """Modal popup chi tiết một signal + order + iching."""

    def show(self, signal: dict) -> None:
        """Tạo window với data từ signal record."""
        ...
```

#### Thay đổi trong `control.py`

1. **Thêm nút "📋 Open Orders"** vào `_build_session_info_section()`:
   ```python
   dpg.add_button(
       label="📋 Open Orders",
       tag="open_orders_btn",
       callback=self._on_open_orders_clicked,
   )
   ```

2. **Thêm click handler cho bảng Latest Signals:**
   ```python
   # Trong _build_latest_signals_table():
   dpg.add_selectable(
       ...,
       callback=self._on_signal_row_clicked,
       user_data=idx,
   )
   ```

3. **Lưu I-Ching data vào signal record** khi nhận `ICHING_RESULT`:
   ```python
   def _on_iching_result(self, payload):
       ...
       # Merge vào signal record có cùng market_id
       market_id = data.get("market_id")
       for signal in self._latest_live_signals:
           if signal.get("market_id") == market_id:
               signal["iching_verdict"] = verdict
               signal["iching_nhat_than"] = data.get("nhat_than")
               signal["iching_nguyet_lenh"] = data.get("nguyet_lenh")
               signal["iching_the_vi_tri"] = data.get("the_vi_tri")
               signal["iching_ung_vi_tri"] = data.get("ung_vi_tri")
               signal["iching_dong_haos"] = data.get("dong_haos", [])
   ```

---

## 4. Decision Log

| # | Quyết định | Lý do | Thay thế đã xem xét |
|---|---|---|---|
| D1 | Whitelist source thay vì xóa filter | Giữ khả năng filter sau này; an toàn hơn xóa hoàn toàn | Xóa filter hoàn toàn |
| D2 | IChingFilter tạo mới trong `__main__.py` thay vì trong `LiveTradingRuntime` | Tách biệt construction khỏi logic; dễ test | Build trong runtime |
| D3 | OpenOrdersFetcher là class riêng (không trong DynamoReader) | SRP — fetch orders ≠ fetch balance; dễ mock test | Thêm vào DynamoReader |
| D4 | Popup dùng `dpg.add_window()` modal (không phải tab mới) | Phù hợp UX với DearPyGui; không phá vỡ layout | Tab mới trong main window |
| D5 | Market question fetch từ gamma-api với local cache | API này public, không cần auth; cache tránh spam | Không fetch, chỉ show market_id |
| D6 | I-Ching data được merge vào signal record theo `market_id` | Cho phép Signal Detail popup hiển thị đầy đủ | Event riêng lưu ngoài signal |
| D7 | "Xem trên Polymarket" dùng `webbrowser.open()` | Đơn giản nhất, không cần embed browser | WebView embedded |

---

## 5. Files cần thay đổi

| File | Loại | Thay đổi |
|---|---|---|
| `src/gui/panels/control.py` | Sửa | Fix source filter (dòng 1009); thêm nút; thêm click handler; merge I-Ching vào signal |
| `src/live_trading/runtime.py` | Sửa | Thêm `iching_filter` param; gọi filter trong `run_cycle()` |
| `src/gui/__main__.py` | Sửa | Khởi tạo `IChingFilter` và truyền vào `LiveTradingRuntime` |
| `src/gui/models/open_orders_fetcher.py` | Mới | Fetch/cancel orders từ CLOB API |
| `src/gui/panels/open_orders_popup.py` | Mới | UI popup danh sách orders |
| `src/gui/panels/signal_detail_popup.py` | Mới | UI popup chi tiết signal |

---

## 6. Assumptions

| # | Assumption |
|---|---|
| A1 | `POLY_ADDRESS` header cho order fetch = EOA address (`0x869dcdf...`); maker param = Gnosis Safe (`0xd16ecbb8...`) |
| A2 | Popup refresh orders khi mở, không auto-refresh liên tục (user click "Refresh" để cập nhật) |
| A3 | `IChingFilter` chỉ khởi tạo nếu `GEMINI_TEXT_API_KEY` có giá trị; nếu thiếu key, filter bị skip dù checkbox bật |
| A4 | Signal Detail popup chỉ hiện I-Ching section nếu signal đó đã có I-Ching data (market_id khớp) |
| A5 | Cancel order trong popup là một thao tác không thể undo — cần confirm dialog nhỏ |

---

## 7. Thứ tự implement đề xuất

```
1. [Nhanh - 10 phút]  Bug #1: Fix source filter trong control.py
2. [Trung - 30 phút]  Bug #2: Wire I-Ching vào LiveTradingRuntime + __main__.py
3. [Lớn   - 90 phút]  Feature: OpenOrdersFetcher + OpenOrdersPopup + nút trong GUI
4. [Trung - 45 phút]  Feature: SignalDetailPopup + click handler + merge I-Ching data
```

**Ưu tiên:** Bug #1 trước — không sửa thì GUI vẫn trắng và không thể test các tính năng khác.
