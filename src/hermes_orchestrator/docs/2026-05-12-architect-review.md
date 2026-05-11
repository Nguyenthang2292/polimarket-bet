# Architectural Review: `hermes_orchestrator` & `live_trading`

**Date:** 2026-05-12  
**Scope:** `src/hermes_orchestrator/` và `src/live_trading/`  
**Files reviewed:**
- `src/hermes_orchestrator/orchestrator.py`
- `src/hermes_orchestrator/live_controller.py`
- `src/hermes_orchestrator/data_collector.py`
- `src/hermes_orchestrator/gemini_reasoner.py`
- `src/hermes_orchestrator/event_monitor.py`
- `src/hermes_orchestrator/hard_limit_validator.py`
- `src/hermes_orchestrator/config_writer.py`
- `src/hermes_orchestrator/__main__.py`
- `src/live_trading/headless_mod/builders.py`
- `src/live_trading/headless_mod/control.py`
- `src/live_trading/headless_mod/tp.py`
- `src/live_trading/headless_mod/runtime.py`
- `src/live_trading/revalidation_service.py`
- `src/live_trading/information_ledger.py`
- `src/live_trading/headless_builders.py`

---

## 1. Tổng quan kiến trúc

Hệ thống triển khai **MAPE-K loop** (Monitor-Analyze-Plan-Execute-Knowledge) từ lý thuyết Autonomic Computing:

- `EventMonitor` = Monitor
- `DataCollector` = Knowledge
- `GeminiReasoner` = Analyze + Plan
- `ConfigWriter + LiveController` = Execute

```
┌─────────────────────────────────────────────────────┐
│               hermes_orchestrator                    │
│                                                      │
│  EventMonitor ──▶ HermesOrchestrator._run_cycle()    │
│  (emergency)          │                              │
│                       ▼                              │
│  DataCollector ──▶ GeminiReasoner ──▶ HardLimitValidator
│  (DynamoDB/APIs)  (AI patch)         (whitelist/caps) │
│                       │                              │
│            ┌──────────┴──────────┐                  │
│            ▼                     ▼                   │
│       ConfigWriter          LiveController           │
│       (YAML file)           (Unix socket)            │
└────────────┬─────────────────────┬──────────────────┘
             │                     │
             ▼                     ▼
    control_config.yaml    /run/polimarket/
                           live-trading-control.sock
             │                     │
             └──────────┬──────────┘
                        ▼
┌─────────────────────────────────────────────────────┐
│                  live_trading                        │
│                                                      │
│  LiveControlServer (Unix socket) ◀────────────────   │
│  FastScanner (prefilter)                             │
│  EnrichmentService (LLM-backed)                      │
│  PositionTakeProfitService                           │
│  PositionThesisRevalidationService (no-LLM)          │
│  InformationTradeLedger (SQLite)                     │
└─────────────────────────────────────────────────────┘
```

### Data Flow & Boundary

```
hermes_orchestrator            live_trading
      │                             │
      │── control_config.yaml ──▶   │ (polling, ~5 sec lag)
      │                             │
      │── Unix socket (sync) ────▶  │ (hot-apply, instant)
      │                             │
      │◀── DynamoDB ────────────    │ (async, eventual)
      │                             │
      │◀── LiveControlServer ────   │ (for status/balance query)
```

---

## 2. Điểm mạnh kiến trúc

| # | Điểm mạnh | Chi tiết |
|---|-----------|---------|
| **A** | **Atomic config write** | `ConfigWriter` dùng `tempfile + fsync + os.replace` — đây là pattern đúng, tránh corrupt config nếu process crash giữa chừng |
| **B** | **Whitelist-based validation** | `HardLimitValidator` whitelist tất cả fields + type + range — tốt hơn blacklist, phòng chống AI hallucination |
| **C** | **Cycle lock** | `asyncio.Lock` ngăn hai cycle chạy đồng thời — đúng cho stateful orchestrator |
| **D** | **Dual apply path** | Ghi file trước, hot-apply qua socket sau, nếu hot-apply fail thì restart — fallback chain hợp lý |
| **E** | **Unix socket cho hot-control** | Không cần HTTP server, không mở port, chạy qua file permission (`hermes` group) — security tốt |
| **F** | **ALLOWED_RESTART_SERVICES whitelist** | Chỉ allow restart đúng 3 service đã biết — ngăn AI đề xuất restart service nguy hiểm |
| **G** | **Shadow mode cho revalidation** | Measure false-positive rate mà không mất tiền — thiết kế rất cẩn thận |
| **H** | **Hard limit validator** | Kiểm tra balance < $20, cap tăng order_max, ngăn disable ALL agents — defense-in-depth tốt |

---

## 3. Các vấn đề kiến trúc

### ISSUE 1 — High: Dual whitelist dẫn đến drift

**Files:** `src/hermes_orchestrator/gemini_reasoner.py:75` và `src/hermes_orchestrator/hard_limit_validator.py:8`

Hai nơi maintain danh sách allowed fields độc lập nhau:
- `MULTI_AGENT_ALLOWED_PATCH_FIELDS` trong `GeminiReasoner` — để inject vào prompt
- `ALLOWED_AGENTS`, `AGENT_FIELDS`, `ROOT_FIELDS`... trong `HardLimitValidator` — để validate

Nếu thêm field mới vào validator mà quên add vào prompt, Gemini sẽ không bao giờ đề xuất field đó. Nếu thêm vào prompt mà quên validator, Gemini đề xuất nhưng bị reject. Cả hai bugs đều **silent** — không có test hay runtime error.

**Recommendation:** Validator nên là single source of truth, và prompt builder nên derive allowed fields từ validator:

```python
# gemini_reasoner.py — derive từ validator thay vì duplicate
from src.hermes_orchestrator.hard_limit_validator import MULTI_AGENT_ALLOWED_PATCH_FIELDS
```

---

### ISSUE 2 — High: `_collect_live_trading_performance()` trả về zeros → EventMonitor mù

**File:** `src/hermes_orchestrator/data_collector.py:158`

```python
return PerformanceSnapshot(
    agent_win_rates={"live_trading": 0.0},
    agent_pnl_usdc={"live_trading": 0.0},
    ensemble_drawdown_pct=0.0,   # ← luôn 0
    consecutive_losses=0,         # ← luôn 0
    ...
)
```

`EventMonitor._should_trigger()` kiểm tra `ensemble_drawdown_pct` và `consecutive_losses`. Với live_trading target, cả hai luôn bằng 0, nên **emergency trigger không bao giờ kích hoạt**. EventMonitor chạy nhưng vô hiệu hóa hoàn toàn cho live_trading mode.

Dữ liệu thực tế có trong `runtime_status.data` (từ `LiveControlServer`) nhưng không được map vào performance fields.

---

### ISSUE 3 — Medium: Double data collection giữa EventMonitor và main cycle

**Files:** `src/hermes_orchestrator/event_monitor.py:37` và `src/hermes_orchestrator/orchestrator.py:79`

```
EventMonitor.run()
  -> collect()        # ← DynamoDB call 1
  -> on_emergency()
     -> _run_cycle()
        -> collect()  # ← DynamoDB call 2 (ngay sau đó)
```

Cả hai dùng cùng `DataCollector` instance nhưng không share state. Khi emergency trigger, toàn bộ data bị collect lại từ đầu — double DynamoDB reads, double external HTTP calls (BTC price, Fear & Greed). Với `throttle_sec=300` thì không thường xuyên, nhưng khi trigger xảy ra lúc DynamoDB đang chậm thì cycle đầu tiên đã lấy data, cycle thứ hai lại fetch lại.

**Recommendation:** Pass `PerformanceSnapshot` từ EventMonitor vào `on_emergency` callback thay vì collect lại:

```python
# event_monitor.py
await self._on_emergency(perf)  # pass collected data

# orchestrator.py
async def _run_cycle(self, perf: PerformanceSnapshot | None = None) -> None:
    ...
    perf_data, ctx = (perf, cached_ctx) if perf else await self._collector.collect()
```

---

### ISSUE 4 — Medium: `ConfigWriter._deep_merge` ghi field vào hai nơi

**File:** `src/hermes_orchestrator/config_writer.py:68`

```python
if key in _LIVE_TRADING_PATCH_KEYS and isinstance(result.get("live_trade"), dict):
    result["live_trade"] = self._deep_merge(result["live_trade"], {key: value})
```

Khi Gemini propose `fast_scan_enabled: true`, ConfigWriter viết vào cả root `fast_scan_enabled` **và** `live_trade.fast_scan_enabled`. Điều này tạo ra:
- Config file có field duplicate ở hai path khác nhau
- Reader phải biết về precedence rules (live_trade.* hay root?)
- Dễ desync nếu một nơi được update mà nơi kia không

**Recommendation:** Chọn một canonical path (`live_trade.*`), chỉ ghi vào đó. Reader đọc từ `live_trade.*` trước, fallback sang root cho backward compat.

---

### ISSUE 5 — Medium: `subprocess.run` cho service restart không có pre-flight check

**File:** `src/hermes_orchestrator/orchestrator.py:113`

```python
subprocess.run(
    ["sudo", "/bin/systemctl", "restart", service],
    check=True, timeout=30,
)
```

Ba vấn đề:
1. Nếu restart service 1 thành công nhưng service 2 fail (`check=True` raises), service 1 đã restart rồi không rollback được — **partial restart state** không được xử lý
2. Không có pre-flight check xem `sudo systemctl` có hoạt động không trước khi apply patch
3. `/bin/systemctl` hardcode — trên một số distro/container path có thể khác

**Recommendation:** Dùng `for/except` riêng cho từng service thay vì để exception lan ra, và thêm startup validation.

---

### ISSUE 6 — Medium: `LiveControlServer._dispatch` dùng string prefix để detect error

**File:** `src/live_trading/headless_mod/control.py:453`

```python
if message.startswith("Usage:") or message.startswith("[ERROR]"):
    return LiveControlResponse(ok=False, ...)
```

Đây là anti-pattern: dùng string content để signal protocol-level error thay vì return type. Một handler muốn return message hợp lệ bắt đầu bằng "Usage:" sẽ bị misclassified là error.

**Recommendation:** Handlers nên raise exception hoặc return `(ok: bool, message: str)` tuple thay vì encode error vào string prefix.

---

### ISSUE 7 — Low: `headless_builders.py` dùng `sys.modules` hijack

**File:** `src/live_trading/headless_builders.py`

```python
_impl = importlib.import_module("src.live_trading.headless_mod.builders")
sys.modules[__name__] = _impl
```

Pattern này gây khó chịu cho IDE/type checker, debugging, và `__file__` attribute. Nếu mục đích là backward compat, thêm `from src.live_trading.headless_mod.builders import *` và deprecation warning sẽ clean hơn.

---

### ISSUE 8 — Low: `LiveTradingController` được khởi tạo mới mỗi lần collect

**File:** `src/hermes_orchestrator/data_collector.py:164`

```python
status = await asyncio.to_thread(LiveTradingController().status)
```

`LiveTradingController()` được tạo mới mỗi chu kỳ collect, inconsistent so với cách `HermesOrchestrator` tạo `self._live_controller` một lần rồi reuse. Không có hại lớn vì socket connection là short-lived, nhưng có thể dẫn đến confusing behavior nếu socket config thay đổi mid-session.

---

### ISSUE 9 — Low: Không có health-check confirm live_trading đã đọc config mới trước restart

Sau `ConfigWriter.apply_patch()` và trước `LiveController.apply_patch()`, có một window (5-10 giây nếu runtime poll mỗi 5 giây) mà live_trading vẫn chạy với config cũ. Restart đảm bảo config được load nhưng cũng gián đoạt service. Không có cơ chế nào confirm runtime đã ack config change trước khi orchestrator tiến sang step tiếp theo.

---

## 4. Đánh giá tổng thể

| Quality Attribute | Điểm | Nhận xét |
|---|---|---|
| **Safety (không mất tiền)** | 8/10 | HardLimitValidator + emergency monitor + shadow mode tốt. Bị giảm vì Issue 2 (live_trading emergency blind) |
| **Reliability** | 7/10 | Atomic write + cycle lock tốt. Bị giảm vì double collect + partial restart risk |
| **Maintainability** | 6/10 | Dual whitelist drift là technical debt lớn, sẽ gây bugs khi mở rộng |
| **Observability** | 7/10 | Structured logs tốt ở revalidation. `hermes_orchestrator` dùng `logging` thay vì `structlog` — inconsistent với phần còn lại |
| **Security** | 8/10 | Unix socket + group permission + service whitelist + allowed fields tốt |
| **Testability** | 6/10 | `DataCollector` phụ thuộc DynamoDB trực tiếp, khó mock; khó test emergency paths vì double collect |

---

## 5. Ưu tiên action

| Priority | Issue | Action |
|---|---|---|
| P0 | Issue 2 | Fix `_collect_live_trading_performance()` map real metrics → EventMonitor hoạt động đúng cho live_trading target |
| P1 | Issue 1 | Merge whitelist về một source of truth trong `HardLimitValidator`, `GeminiReasoner` derive từ đó |
| P2 | Issue 3 | Pass collected `PerformanceSnapshot` vào emergency callback để tránh double DynamoDB reads |
| P3 | Issue 4 | Quyết định canonical config path, bỏ dual-write trong `ConfigWriter._deep_merge` |
| P4 | Issue 5 | Add per-service error handling trong `_restart_targets()`, thêm pre-flight check |
| P5 | Issue 6 | Refactor control handlers trả về structured result thay vì encode error vào string prefix |
| P6 | Issue 7 | Bỏ `sys.modules` hijack trong `headless_builders.py` |
| P7 | Issue 8 | Reuse `LiveTradingController` instance trong `DataCollector` |
