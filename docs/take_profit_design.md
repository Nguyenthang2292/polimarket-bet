# Take Profit Feature — Thiết Kế Chi Tiết (v2)

**Ngày:** 2026-04-05
**Scope:** Live Trading Only
**Trạng thái:** Design Confirmed — Ready for Implementation
**Thay đổi so với v1:** TP chạy như background thread độc lập, không còn inline trong `run_cycle()`

---

## 1. Tổng Quan

| Hạng mục | Nội dung |
|---|---|
| **Tính năng** | Take Profit tự động cho Live Trading |
| **Điều kiện trigger** | `(current_balance − tp_baseline) / tp_baseline ≥ x%` |
| **Hành động** | Cancel toàn bộ open orders qua Polymarket CLOB (kể cả lệnh mở thủ công), sau đó tiếp tục scan |
| **Reset baseline** | Sau mỗi lần trigger thành công: `tp_baseline ← current_balance` |
| **Retry** | 3 lần nếu `cancel_all()` thất bại, backoff tuyến tính |
| **Cấu hình** | GUI only (in-memory), checkbox bật/tắt + input `x%` mặc định **10%** |
| **API** | `py-clob-client: sdk_client.cancel_all()` → `DELETE /cancel-all` |
| **Thông báo** | Log lên GUI Live Logs khi trigger |
| **Thread model** | TP chạy `threading.Thread` riêng, start/stop theo GUI checkbox |
| **Tần suất check** | Cố định **30 giây**, độc lập với trading cycle (~300s) |
| **Khi cancel đang chạy** | Trading `run_cycle()` skip toàn bộ (return early) |
| **Khi scan off** | TP thread vẫn chạy — monitor và cancel kể cả lệnh mở thủ công |

---

## 2. Kiến Trúc Tổng Thể

```
GUI (ControlPanel)
  └─ checkbox: take_profit_enabled  ──► set_enabled(True/False)
  └─ input:   take_profit_pct            │
  └─ display: tp_baseline, pnl%          │ start/stop TP thread
        │                                ▼
        │                      TakeProfitMonitor._start_thread()
        │  set_take_profit_pct()          │
        ▼                                │
ControlProxy  (in-memory only)           │ loop every 30s
        │                                ▼
        │                      TakeProfitMonitor._monitor_loop()
        │                                │
        │                         _get_balance() via DynamoReader
        │                                │
        │                         check_and_execute(balance)
        │                                │
        │                    pnl% >= target? ──► NO: sleep, repeat
        │                                │
        │                               YES:
        │                         _tp_cancelling.set()       ◄──┐
        │                         cancel_all() [retry ≤3]       │ shared Event
        │                         _tp_cancelling.clear()         │
        │                         reset baseline                  │
        │                                                         │
LiveTradingRuntime.run_cycle()                                    │
  └─ if _tp_cancelling.is_set(): return ──────────────────────────┘
  └─ (tiếp tục bình thường nếu flag clear)
        │
        ▼
AppEventBus → LOG_LINE event → GUI Logs panel
```

---

## 3. Components Chi Tiết

### 3.1 `src/execution/take_profit_monitor.py` (TẠO MỚI)

```python
from __future__ import annotations

import asyncio
import threading
from dataclasses import dataclass
from typing import Any, Protocol
import structlog

logger = structlog.get_logger()

MAX_CANCEL_RETRIES = 3
MONITOR_INTERVAL_SECONDS = 30.0


class CLOBClientLike(Protocol):
    async def cancel_all(self) -> CancelAllResult: ...


class DynamoReaderLike(Protocol):
    def get_account_balance_allowance(self) -> dict[str, Any] | None: ...


@dataclass
class CancelAllResult:
    canceled: list[str]
    not_canceled: dict[str, str]
    success: bool
    error: str | None = None


@dataclass
class TakeProfitResult:
    triggered: bool
    current_pnl_pct: float
    target_pct: float
    baseline: float
    current_balance: float
    canceled_count: int = 0
    failed_count: int = 0
    error: str | None = None


class TakeProfitMonitor:
    """
    Monitor PnL theo account-level và trigger cancel_all khi đạt ngưỡng.

    Chạy như background thread độc lập:
    - Start khi GUI bật checkbox Enable
    - Stop khi GUI tắt checkbox
    - Vẫn chạy kể cả khi scan_enabled=False (để cancel lệnh mở thủ công)
    - Expose threading.Event _tp_cancelling để LiveTradingRuntime skip cycle khi cần
    """

    def __init__(
        self,
        *,
        clob_client: CLOBClientLike | None = None,
        dynamo_reader: DynamoReaderLike | None = None,
        enabled: bool = False,
        target_pct: float = 10.0,
        event_bus: Any | None = None,
    ) -> None:
        self._clob_client = clob_client
        self._dynamo_reader = dynamo_reader
        self._enabled = False  # managed via set_enabled()
        self._target_pct = max(0.1, float(target_pct))
        self._tp_baseline: float | None = None
        self._event_bus = event_bus

        # Threading primitives
        self._tp_cancelling = threading.Event()   # shared với LiveTradingRuntime
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

        if enabled:
            self.set_enabled(True)

    # ------------------------------------------------------------------ #
    #  Public interface
    # ------------------------------------------------------------------ #

    @property
    def tp_cancelling_event(self) -> threading.Event:
        """Trả về Event để inject vào LiveTradingRuntime."""
        return self._tp_cancelling

    @property
    def is_enabled(self) -> bool:
        return self._enabled

    @property
    def target_pct(self) -> float:
        return self._target_pct

    @property
    def tp_baseline(self) -> float | None:
        return self._tp_baseline

    def set_enabled(self, value: bool) -> None:
        self._enabled = bool(value)
        logger.info("take_profit.enabled_changed", enabled=self._enabled)
        if self._enabled:
            self._start_thread()
        else:
            self._stop_thread()

    def set_target_pct(self, value: float) -> None:
        self._target_pct = max(0.1, float(value))

    def set_clob_client(self, clob_client: CLOBClientLike) -> None:
        self._clob_client = clob_client

    def set_dynamo_reader(self, dynamo_reader: DynamoReaderLike) -> None:
        self._dynamo_reader = dynamo_reader

    def reset_baseline(self, balance: float | None = None) -> None:
        self._tp_baseline = balance

    # ------------------------------------------------------------------ #
    #  Thread lifecycle
    # ------------------------------------------------------------------ #

    def _start_thread(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._monitor_loop,
            daemon=True,
            name="take-profit-monitor",
        )
        self._thread.start()
        logger.info("take_profit.thread_started")

    def _stop_thread(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
        self._tp_cancelling.clear()  # đảm bảo cycle không bị block sau khi tắt TP
        self._thread = None
        logger.info("take_profit.thread_stopped")

    def _monitor_loop(self) -> None:
        """Chạy trong background thread. Check balance mỗi 30s."""
        logger.info("take_profit.monitor_loop_started")
        while not self._stop_event.is_set():
            self._stop_event.wait(timeout=MONITOR_INTERVAL_SECONDS)
            if self._stop_event.is_set():
                break
            balance = self._get_balance()
            if balance is not None:
                try:
                    asyncio.run(self.check_and_execute(balance))
                except Exception as exc:
                    logger.warning("take_profit.monitor_loop_error", error=str(exc))
        logger.info("take_profit.monitor_loop_stopped")

    # ------------------------------------------------------------------ #
    #  Core logic
    # ------------------------------------------------------------------ #

    def _get_balance(self) -> float | None:
        if self._dynamo_reader is None:
            return None
        try:
            info = self._dynamo_reader.get_account_balance_allowance()
            if isinstance(info, dict):
                raw = info.get("account_balance")
                return float(raw) if raw is not None else None
        except Exception as exc:
            logger.warning("take_profit.balance_fetch_failed", error=str(exc))
        return None

    async def check_and_execute(self, current_balance: float) -> TakeProfitResult:
        """
        Kiểm tra ngưỡng PnL và trigger cancel_all nếu cần.
        Không raise exception — mọi lỗi đều được xử lý nội bộ.
        """
        if self._tp_baseline is None:
            self._tp_baseline = current_balance
            logger.info("take_profit.baseline_initialized", baseline=current_balance)

        baseline = self._tp_baseline
        pnl_pct = ((current_balance - baseline) / baseline * 100.0) if baseline > 0 else 0.0

        base_result = TakeProfitResult(
            triggered=False,
            current_pnl_pct=pnl_pct,
            target_pct=self._target_pct,
            baseline=baseline,
            current_balance=current_balance,
        )

        if pnl_pct < self._target_pct:
            return base_result

        # --- Threshold đạt: trigger take profit ---
        logger.info(
            "take_profit.threshold_reached",
            current_balance=current_balance,
            baseline=baseline,
            pnl_pct=pnl_pct,
            target_pct=self._target_pct,
        )
        self._publish_log(
            f"TAKE PROFIT triggered! PnL={pnl_pct:.2f}% >= target={self._target_pct:.1f}%. "
            f"Cancelling all open orders...",
            level="info",
        )

        self._tp_cancelling.set()  # pause trading cycle
        try:
            cancel_result = await self._cancel_all_with_retry()

            if cancel_result.success:
                self._tp_baseline = current_balance
                self._publish_log(
                    f"TAKE PROFIT complete. Canceled {len(cancel_result.canceled)} orders. "
                    f"New baseline: {current_balance:.2f} USDC. Resuming scan...",
                    level="info",
                )
                logger.info(
                    "take_profit.executed",
                    canceled=len(cancel_result.canceled),
                    not_canceled=len(cancel_result.not_canceled),
                    new_baseline=current_balance,
                )
            else:
                self._publish_log(
                    f"TAKE PROFIT: cancel_all failed after {MAX_CANCEL_RETRIES} retries. "
                    f"Error: {cancel_result.error}. Baseline NOT reset.",
                    level="warning",
                )
                logger.warning("take_profit.cancel_failed", error=cancel_result.error)
        finally:
            self._tp_cancelling.clear()  # luôn resume, kể cả khi lỗi

        return TakeProfitResult(
            triggered=True,
            current_pnl_pct=pnl_pct,
            target_pct=self._target_pct,
            baseline=baseline,
            current_balance=current_balance,
            canceled_count=len(cancel_result.canceled),
            failed_count=len(cancel_result.not_canceled),
            error=cancel_result.error,
        )

    async def _cancel_all_with_retry(self) -> CancelAllResult:
        if self._clob_client is None:
            return CancelAllResult(
                canceled=[], not_canceled={}, success=False,
                error="CLOBClient not configured",
            )

        last_error: str | None = None
        for attempt in range(1, MAX_CANCEL_RETRIES + 1):
            try:
                result = await self._clob_client.cancel_all()
                if result.success:
                    return result
                last_error = result.error or "cancel_all returned failure"
                logger.warning("take_profit.cancel_retry", attempt=attempt, error=last_error)
            except Exception as exc:
                last_error = str(exc)
                logger.warning("take_profit.cancel_exception", attempt=attempt, error=last_error)
            if attempt < MAX_CANCEL_RETRIES:
                await asyncio.sleep(1.0 * attempt)

        return CancelAllResult(
            canceled=[], not_canceled={}, success=False,
            error=f"Failed after {MAX_CANCEL_RETRIES} retries: {last_error}",
        )

    def _publish_log(self, message: str, level: str = "info") -> None:
        if self._event_bus is None:
            return
        try:
            self._event_bus.publish(
                "LOG_LINE",
                {"level": level, "message": message, "scope": "take_profit", "source": "take_profit_monitor"},
            )
        except Exception:
            pass
```

---

### 3.2 Bổ Sung vào `src/execution/clob_client.py`

```python
# Thêm import ở top:
from src.execution.take_profit_monitor import CancelAllResult

# Thêm method vào class CLOBClient:
async def cancel_all(self) -> CancelAllResult:
    """Cancel toàn bộ open orders. Gọi DELETE /cancel-all qua SDK."""
    if self.dry_run:
        logger.info("clob.dry_run_cancel_all")
        return CancelAllResult(canceled=["dry-run-order-1"], not_canceled={}, success=True)

    sdk_client = self._sdk_client()
    try:
        payload = await asyncio.to_thread(sdk_client.cancel_all)
    except Exception as exc:
        raise CLOBError(f"CLOB cancel_all failed: {exc}") from exc

    if not isinstance(payload, dict):
        raise CLOBError(f"CLOB cancel_all response invalid: {payload!r}")

    canceled = payload.get("canceled") or []
    not_canceled = payload.get("not_canceled") or {}
    if isinstance(not_canceled, list):
        not_canceled = {str(i): "unknown" for i in not_canceled}

    return CancelAllResult(
        canceled=list(canceled),
        not_canceled=dict(not_canceled),
        success=True,
    )
```

> **Lưu ý**: Nếu muốn tránh circular import, tách `CancelAllResult` ra `src/execution/cancel_models.py` riêng.

---

### 3.3 Sửa `src/live_trading/runtime.py`

#### Constructor — thêm param

```python
import threading
from src.execution.take_profit_monitor import TakeProfitMonitor

class LiveTradingRuntime:
    def __init__(
        self,
        *,
        bus: AppEventBus,
        tp_cancelling: threading.Event | None = None,  # NEW — inject từ TakeProfitMonitor
        # ... giữ nguyên các param hiện có ...
    ) -> None:
        # ... code hiện có ...
        self._tp_cancelling = tp_cancelling  # NEW
```

#### `run_cycle()` — thêm guard ở đầu

```python
async def run_cycle(self) -> None:
    if settings.paper_mode:
        self._publish_live_status(engine_state="STOPPED", scan_state="STOPPED")
        return

    # ── TAKE PROFIT GUARD ────────────────────────────────────────────────
    if self._tp_cancelling is not None and self._tp_cancelling.is_set():
        self._publish_live_status(engine_state="RUNNING", scan_state="IDLE")
        logger.info("live.cycle_skipped_tp_cancelling")
        return
    # ── END GUARD ────────────────────────────────────────────────────────

    self._publish_live_status(engine_state="RUNNING", scan_state="SCANNING")
    # ... phần còn lại giữ nguyên ...
```

---

### 3.4 Sửa `src/gui/models/control_proxy.py`

```python
from src.execution.take_profit_monitor import TakeProfitMonitor

class ControlProxy:
    def __init__(
        self,
        kill_switch: KillSwitch | None = None,
        circuit_breaker: CircuitBreaker | None = None,
        config_store: ControlConfigStore | None = None,
        take_profit_monitor: TakeProfitMonitor | None = None,  # NEW
    ) -> None:
        self._ks = kill_switch or KillSwitch()
        self._cb = circuit_breaker or CircuitBreaker()
        self._store = config_store or ControlConfigStore()
        self._tp_monitor = take_profit_monitor  # NEW
        self._load_persisted()

    def set_take_profit_enabled(self, value: bool) -> None:
        if self._tp_monitor is not None:
            self._tp_monitor.set_enabled(value)

    def set_take_profit_pct(self, value: float) -> None:
        if self._tp_monitor is not None:
            self._tp_monitor.set_target_pct(value)

    def get_take_profit_state(self) -> dict:
        if self._tp_monitor is None:
            return {"enabled": False, "target_pct": 10.0, "baseline": None}
        return {
            "enabled": self._tp_monitor.is_enabled,
            "target_pct": self._tp_monitor.target_pct,
            "baseline": self._tp_monitor.tp_baseline,
        }
```

---

### 3.5 Sửa `src/gui/panels/control.py`

```python
def _build_take_profit_section(self) -> None:
    dpg.add_spacer(height=8)
    dpg.add_separator()
    dpg.add_spacer(height=4)
    dpg.add_text("Take Profit", color=(123, 237, 159))

    with dpg.group(horizontal=True):
        dpg.add_checkbox(
            label="Enable",
            tag="tp_enabled_toggle",
            default_value=False,
            callback=self._on_tp_enabled_toggle,
        )
        dpg.add_spacer(width=16)
        dpg.add_text("Target %:")
        dpg.add_input_float(
            tag="tp_target_pct_input",
            default_value=10.0,
            min_value=0.1,
            max_value=1000.0,
            min_clamped=True,
            max_clamped=True,
            width=90,
            step=0.5,
            callback=self._on_tp_target_pct_changed,
        )

    dpg.add_spacer(height=4)
    with dpg.group(horizontal=True):
        dpg.add_text("Baseline (USDC):")
        dpg.add_spacer(width=6)
        dpg.add_text("-", tag="tp_baseline_display")
        dpg.add_spacer(width=20)
        dpg.add_text("Session PnL%:")
        dpg.add_spacer(width=6)
        dpg.add_text("-", tag="tp_pnl_display")

def _on_tp_enabled_toggle(self, _sender: Any, app_data: Any) -> None:
    self._proxy.set_take_profit_enabled(bool(app_data))

def _on_tp_target_pct_changed(self, _sender: Any, app_data: Any) -> None:
    self._proxy.set_take_profit_pct(float(app_data))
```

Gọi từ `_build_live_monitoring_section()`:
```python
self._build_take_profit_section()  # thêm sau phần "Live Policy"
```

---

### 3.6 Wiring tại App Entrypoint (`src/gui/__main__.py`)

```python
from src.execution.take_profit_monitor import TakeProfitMonitor
from src.execution.clob_client import CLOBClient

# Tạo monitor (shared object, in-memory, thread chưa start)
tp_monitor = TakeProfitMonitor(
    event_bus=bus,
    enabled=False,
    target_pct=10.0,
)

# Inject dependencies
if not settings.paper_mode:
    clob_client = CLOBClient(...)   # đã tạo sẵn khi build executor
    tp_monitor.set_clob_client(clob_client)
    tp_monitor.set_dynamo_reader(dynamo_reader)

# Pass vào các components
control_proxy = ControlProxy(..., take_profit_monitor=tp_monitor)

live_runtime = LiveTradingRuntime(
    ...,
    tp_cancelling=tp_monitor.tp_cancelling_event,  # inject shared Event
)
```

---

## 4. Data Flow Chi Tiết

```
[Background Thread: take-profit-monitor]  mỗi 30s
  └─ DynamoReader.get_account_balance_allowance()
  └─ check_and_execute(balance)
       ├─ tp_baseline is None? → set tp_baseline = balance
       ├─ pnl_pct < target_pct → return triggered=False
       └─ pnl_pct >= target_pct:
             ├─ _tp_cancelling.set()         ← PAUSE trading
             ├─ Publish LOG_LINE("triggered")
             ├─ cancel_all() [retry ≤3, backoff 1s/2s]
             │     └─ DELETE /cancel-all  (tất cả orders, kể cả thủ công)
             ├─ SUCCESS: tp_baseline = current_balance
             │           Publish LOG_LINE("complete")
             ├─ FAILURE: Publish LOG_LINE("failed")
             │           Baseline KHÔNG reset
             └─ finally: _tp_cancelling.clear()  ← RESUME trading

[Trading Thread: live-trading-runtime]  mỗi ~300s
  └─ run_cycle()
       ├─ _tp_cancelling.is_set()? → return (skip cycle)
       └─ tiếp tục bình thường: fetch → enrich → decide → execute
```

---

## 5. Edge Cases & Xử Lý Lỗi

| Tình huống | Xử Lý |
|---|---|
| `DynamoReader` null hoặc lỗi | Skip check, log warning, không crash |
| `CLOBClient` chưa inject | Return error, log warning, không crash |
| `cancel_all()` thất bại 3 lần | Log warning, baseline KHÔNG reset, `_tp_cancelling.clear()` qua `finally` |
| `tp_baseline = 0` hoặc âm | pnl_pct = 0, không trigger |
| Balance giảm sau trigger | Baseline đã reset thấp hơn → cần tăng x% mới trigger lại |
| `dry_run=True` | Mock cancel, không gọi API thật |
| App restart | `enabled=False`, thread không start, `tp_baseline=None` |
| Partial cancel (`not_canceled` có items) | Vẫn reset baseline; log danh sách thất bại |
| TP trigger khi trading cycle đang giữa vòng lặp candidates | Cycle hiện tại hoàn thành; cycle tiếp theo mới bị skip |
| GUI tắt TP khi `_tp_cancelling` đang set | `_stop_thread()` gọi `_tp_cancelling.clear()` → resume trading |

---

## 6. Decision Log

| # | Quyết Định | Alternatives | Lý Do Chọn |
|---|---|---|---|
| D1 | Scope: Live Trading only | Paper + Live | Đơn giản hoá, rủi ro thấp hơn |
| D2 | PnL tính session-level (account_balance) | Per-position, portfolio | Phản ánh balance thực tế toàn tài khoản |
| D3 | Cancel all + tiếp tục scan | Dừng hẳn | Linh hoạt, "harvest & continue" |
| D4 | Reset baseline sau mỗi trigger thành công | Reset ngày, không reset | Trigger nhiều lần trong phiên được |
| D5 | Retry 3 lần + backoff tuyến tính | No retry, circuit breaker | Đủ robust, không over-engineer |
| D6 | In-memory only (GUI) | .env + GUI | YAGNI; restart = safe default (off) |
| D7 | Background thread 30s | Inline trong run_cycle | Tần suất cao hơn, không block cycle |
| D8 | `threading.Event` cho pause | `asyncio.Lock`, KillSwitch | Consistent với pattern codebase; cross-thread safe; KillSwitch gọi AWS SSM |
| D9 | Thread start/stop theo GUI checkbox | Start cùng runtime | TP cần chạy kể cả khi scan off (cancel lệnh thủ công) |
| D10 | Skip toàn bộ cycle khi cancelling | Chỉ skip execute | Tránh enrich lãng phí khi biết sẽ không execute |
| D11 | `DynamoReader` inject vào `TakeProfitMonitor` | Đọc balance qua runtime | Thread độc lập cần tự đọc balance |
| D12 | `cancel_all()` hủy mọi orders kể cả thủ công | Chỉ hủy orders của bot | Đây là intent của user — account-level guardian |

---

## 7. Implementation Plan (5 Phases)

### ✅ DONE Phase 1 — Core Service
- [x] Tạo `src/execution/take_profit_monitor.py`
  - Classes: `CancelAllResult`, `TakeProfitResult`, `TakeProfitMonitor`
  - Thread: `_start_thread()`, `_stop_thread()`, `_monitor_loop()`
  - Logic: `check_and_execute()`, `_cancel_all_with_retry()`, `_get_balance()`
  - Primitives: `_tp_cancelling: threading.Event`, `_stop_event: threading.Event`

### ✅ DONE Phase 2 — CLOB Extension
- [x] Bổ sung `cancel_all()` vào `src/execution/clob_client.py`
  - Dry run branch
  - `asyncio.to_thread(sdk_client.cancel_all)`
  - Parse response → `CancelAllResult`

### ✅ DONE Phase 3 — Runtime Integration
- [x] Sửa `LiveTradingRuntime.__init__()`: nhận `tp_cancelling: threading.Event | None`
- [x] Thêm TP guard block vào đầu `run_cycle()` (sau paper_mode check)

### ✅ DONE Phase 4 — GUI & ControlProxy
- [x] Sửa `ControlProxy`: thêm `_tp_monitor`, 3 methods mới
- [x] Thêm `_build_take_profit_section()` vào `ControlPanel`
- [x] Wire callbacks `_on_tp_enabled_toggle`, `_on_tp_target_pct_changed`

### ✅ DONE Phase 5 — Wiring & Testing
- [x] Wire `TakeProfitMonitor` tại `src/gui/__main__.py`
- [x] Inject `tp_cancelling_event` vào `LiveTradingRuntime`
- [x] Unit test `TakeProfitMonitor` với mock CLOBClient + mock DynamoReader
- [x] Unit test thread start/stop lifecycle
- [x] Unit test `_tp_cancelling` flag set/clear trong `check_and_execute()`
- [x] Smoke test với `dry_run=True`

---

## 8. Files Cần Thay Đổi

| File | Loại thay đổi |
|---|---|
| `src/execution/take_profit_monitor.py` | **TẠO MỚI** |
| `src/execution/clob_client.py` | Bổ sung `cancel_all()` |
| `src/live_trading/runtime.py` | Thêm `tp_cancelling` param + guard đầu `run_cycle()` |
| `src/gui/models/control_proxy.py` | Thêm `take_profit_monitor` + 3 methods |
| `src/gui/panels/control.py` | Thêm Take Profit UI section |
| `src/gui/__main__.py` (hoặc tương đương) | Wire `TakeProfitMonitor`, inject `tp_cancelling_event` |

---

*Thiết kế v2 đã qua review và sẵn sàng để implement.*
