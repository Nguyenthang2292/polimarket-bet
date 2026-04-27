# Design: Live Trading Headless (No I-Ching Filter)

**Date:** 2026-04-27  
**Status:** Approved  
**File mới:** `src/live_trading/headless.py`  
**Chạy bằng:** `python -m src.live_trading.headless`

---

## 1. Mục tiêu

Tạo một standalone headless process chạy toàn bộ pipeline live trading
(`fetch → enrich → decide → execute`) **không có I-Ching filter**, không cần GUI.
Pattern mirror `src/multi_agent/headless.py` — một file duy nhất, không thêm
bootstrap module riêng.

---

## 2. File cần tạo / sửa

| File | Hành động | Ghi chú |
|------|-----------|---------|
| `src/live_trading/headless.py` | **Tạo mới** | Toàn bộ logic nằm đây |
| `pyproject.toml` | **Sửa** | Thêm script entry `live-headless` |
| Không file nào khác | — | `LiveTradingRuntime` đã hỗ trợ `iching_filter=None` |

---

## 3. Architecture

```
python -m src.live_trading.headless
         │
         ▼
      main()  ←── async, entrypoint chính
         │
         ├─ load_dotenv(".env")
         ├─ configure logging  (basicConfig + structlog, giống runtime.py)
         ├─ _validate_env()    (kiểm tra env vars bắt buộc)
         │
         ├─ _build_enrichment_service()
         │     GrokClient
         │     RotatingGeminiClient  (GEMINI_API_KEYS hoặc GEMINI_TEXT_API_KEY)
         │     SerpApiClient
         │     PyTrendsAdapter
         │     DataGatherer → SignalExtractor → EnrichmentService
         │
         ├─ _build_dynamo_reader()   (đọc bankroll, optional)
         ├─ _build_open_orders_fetcher()  (đếm open positions, optional)
         │
         ├─ bus = AppEventBus()
         ├─ bus.subscribe("LIVE_SIGNAL_EVENT", _log_signal)
         ├─ bus.subscribe("LIVE_STATUS",        _log_status)
         │
         ├─ _DrainThread(bus).start()   (daemon thread, drain mỗi 100 ms)
         │
         ├─ runtime = LiveTradingRuntime(
         │       bus=bus,
         │       iching_filter=None,       ← KEY: không có filter
         │       enrichment_service=...,
         │       dynamo_reader=...,
         │       open_position_counter=...,
         │       poll_seconds=settings.paper_scan_interval_sec,
         │       market_limit=settings.paper_scan_market_limit,
         │   )
         ├─ runtime.start()
         │
         ├─ _install_signal_handlers(stop_event)   (SIGINT / SIGTERM)
         ├─ await stop_event.wait()
         │
         └─ runtime.stop()
            _drain_thread.stop()
```

---

## 4. Các component nội bộ

### 4.1 `_DrainThread`

```python
class _DrainThread:
    """Daemon thread gọi bus.drain() định kỳ thay cho GUI render loop."""
    def __init__(self, bus: AppEventBus, interval: float = 0.1) -> None: ...
    def start(self) -> None: ...
    def stop(self) -> None: ...   # set stop_event, join với timeout=2s
```

- Chạy vòng lặp: `bus.drain()` → `sleep(interval)`.
- Daemon thread → tự chết khi process exit.
- `stop()` được gọi trong `finally` block của `main()`.

### 4.2 `_log_signal(payload)` / `_log_status(payload)`

Subscriber đơn giản — log ra console bằng `structlog`:

```
_log_signal:  logger.info("headless.live_signal", **payload)
_log_status:  logger.info("headless.live_status",  **payload)
```

Không có side effect khác. Các thông tin quan trọng (market_id, action, phase,
confidence_score, agreement_ratio) đều có trong payload của `LIVE_SIGNAL_EVENT`.

### 4.3 `_validate_env()`

Raise `RuntimeError` nếu thiếu bất kỳ key nào trong danh sách bắt buộc:

```python
_REQUIRED_KEYS = (
    "POLYMARKET_HOST",
    "POLYMARKET_PRIVATE_KEY",
    "POLYMARKET_API_KEY",
    "POLYMARKET_API_SECRET",
    "POLYMARKET_API_PASSPHRASE",
    "POLYMARKET_FUNDER_ADDRESS",
    "GROK_API_KEY",
)
# Ít nhất một trong hai phải có:
# GEMINI_TEXT_API_KEY  hoặc  GEMINI_API_KEYS
```

`SERPAPI_API_KEY` và AWS keys là **optional** — runtime hoạt động degraded nếu thiếu.

### 4.4 `_build_enrichment_service()`

Reuse logic từ `__main__.py` (lines 593–650). Ưu tiên:
1. `GEMINI_API_KEYS` → `RotatingGeminiClient` (nhiều key, round-robin)
2. `GEMINI_TEXT_API_KEY` → `GeminiTextClient` (single key)

Trả về `EnrichmentService | None`. Nếu không build được (thiếu Gemini key),
`LiveTradingRuntime` fallback sang `_build_default_enrichment_service()` tự động.

### 4.5 `_build_dynamo_reader()`

Tạo `DynamoReader` từ `settings`. Trả về `None` nếu thiếu AWS credentials —
runtime sẽ dùng `settings.paper_starting_bankroll` làm bankroll fallback.

### 4.6 `_install_signal_handlers(stop_event: asyncio.Event)`

```python
import signal

def _install_signal_handlers(stop_event: asyncio.Event) -> None:
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop_event.set)
```

Graceful shutdown: SIGINT (Ctrl+C) hoặc SIGTERM đều trigger `stop_event.set()`.

---

## 5. Data flow chi tiết

```
LiveTradingRuntime._loop()           (background thread)
    │
    ├─ fetch_sports_markets()
    ├─ filter_markets_by_horizon()
    ├─ _candidate_is_tradable()
    ├─ for candidate in top-N:
    │     enrich_only(candidate)     → EnrichedSignalEvent
    │     DecisionEngine.decide()    → TradeDecisionEvent
    │     [iching_filter] SKIPPED    ← không có
    │     quote_resolver.resolve()
    │     trade_executor.execute_enter()
    │     bus.publish("LIVE_SIGNAL_EVENT", {...})
    │
    └─ bus.publish("LIVE_STATUS", {...})

_DrainThread (daemon, 100ms interval)
    └─ bus.drain()
         ├─ _log_signal(payload)  → structlog stdout
         └─ _log_status(payload)  → structlog stdout
```

---

## 6. Env vars

| Env var | Bắt buộc | Mô tả |
|---------|----------|-------|
| `POLYMARKET_HOST` | Có | API host |
| `POLYMARKET_PRIVATE_KEY` | Có | Wallet private key |
| `POLYMARKET_API_KEY` | Có | CLOB API key |
| `POLYMARKET_API_SECRET` | Có | CLOB API secret |
| `POLYMARKET_API_PASSPHRASE` | Có | CLOB passphrase |
| `POLYMARKET_FUNDER_ADDRESS` | Có | Funder address |
| `GROK_API_KEY` | Có | Grok enrichment |
| `GEMINI_TEXT_API_KEY` | Có* | Gemini (single key) |
| `GEMINI_API_KEYS` | Có* | Gemini (multi-key pool, ưu tiên hơn) |
| `SERPAPI_API_KEY` | Không | SERP search (degraded nếu thiếu) |
| `AWS_ACCESS_KEY_ID` | Không | DynamoDB bankroll reader |
| `AWS_SECRET_ACCESS_KEY` | Không | DynamoDB bankroll reader |
| `AWS_DEFAULT_REGION` | Không | DynamoDB region |
| `LOG_LEVEL` | Không | Default: `INFO` |
| `HTTPX_LOG_LEVEL` | Không | Default: `WARNING` |

*Bắt buộc ít nhất một trong `GEMINI_TEXT_API_KEY` hoặc `GEMINI_API_KEYS`.

---

## 7. Error handling

| Tình huống | Hành vi |
|-----------|---------|
| Thiếu env var bắt buộc | `_validate_env()` raise `RuntimeError`, process exit trước khi khởi động |
| DynamoReader không build được | Log warning, runtime dùng `paper_starting_bankroll` fallback |
| EnrichmentService fail (per-market) | Runtime log + publish `LIVE_SIGNAL_EVENT(phase="ERROR")`, tiếp tục market tiếp theo |
| `fetch_sports_markets()` fail | Runtime log + publish `LIVE_STATUS(scan_state="ERROR")`, chờ poll_seconds rồi retry |
| SIGINT / SIGTERM | `stop_event.set()` → `runtime.stop()` → `_drain_thread.stop()` → exit sạch |
| Unhandled exception trong `main()` | Log traceback, exit code 1 |

---

## 8. pyproject.toml — Script entry point

Thêm vào section `[project.scripts]`:

```toml
[project.scripts]
live-headless = "src.live_trading.headless:main_sync"
```

`main_sync` là wrapper đồng bộ:

```python
def main_sync() -> None:
    asyncio.run(main())

if __name__ == "__main__":
    main_sync()
```

Có thể chạy bằng hai cách:
```bash
python -m src.live_trading.headless
# hoặc sau khi pip install -e .
live-headless
```

---

## 9. Không làm gì

- **Không** tạo GUI panel mới.
- **Không** tạo tab mới trong `app.py`.
- **Không** sửa `LiveTradingRuntime` — `iching_filter=None` đã được hỗ trợ.
- **Không** tạo `bootstrap.py` riêng — logic đủ nhỏ để nằm trong `headless.py`.
- **Không** tích hợp vào `entrypoint.py` hiện có.
- **Không** thêm Telegram notifier (khác với `multi_agent/headless.py` — CTRL tab cũng không có).

---

## 10. Cấu trúc file `headless.py` (skeleton)

```python
# src/live_trading/headless.py
from __future__ import annotations

import asyncio
import logging
import os
import signal
import threading
import time
from pathlib import Path
from typing import Any

import structlog
from dotenv import load_dotenv

from src.config import settings
from src.gui.event_bus import AppEventBus
from src.live_trading.runtime import LiveTradingRuntime

logger = structlog.get_logger()

_REQUIRED_KEYS: tuple[str, ...] = (
    "POLYMARKET_HOST",
    "POLYMARKET_PRIVATE_KEY",
    "POLYMARKET_API_KEY",
    "POLYMARKET_API_SECRET",
    "POLYMARKET_API_PASSPHRASE",
    "POLYMARKET_FUNDER_ADDRESS",
    "GROK_API_KEY",
)


class _DrainThread:
    def __init__(self, bus: AppEventBus, interval: float = 0.1) -> None: ...
    def start(self) -> None: ...
    def stop(self) -> None: ...


def _validate_env() -> None: ...
def _build_enrichment_service() -> Any | None: ...
def _build_dynamo_reader() -> Any | None: ...
def _build_open_orders_fetcher() -> Any | None: ...
def _install_signal_handlers(stop_event: asyncio.Event) -> None: ...
def _log_signal(payload: dict[str, Any] | None) -> None: ...
def _log_status(payload: dict[str, Any] | None) -> None: ...


async def main() -> None:
    load_dotenv(dotenv_path=Path(__file__).parents[2] / ".env", override=False)
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper(), ...)
    _validate_env()

    enrichment_service = _build_enrichment_service()
    dynamo_reader = _build_dynamo_reader()
    open_orders_fetcher = _build_open_orders_fetcher()
    open_position_counter = (
        open_orders_fetcher.fetch_open_order_count
        if open_orders_fetcher is not None else None
    )

    bus = AppEventBus()
    bus.subscribe("LIVE_SIGNAL_EVENT", _log_signal)
    bus.subscribe("LIVE_STATUS", _log_status)

    drain_thread = _DrainThread(bus)
    drain_thread.start()

    runtime = LiveTradingRuntime(
        bus=bus,
        iching_filter=None,
        enrichment_service=enrichment_service,
        dynamo_reader=dynamo_reader,
        open_position_counter=open_position_counter,
        poll_seconds=settings.paper_scan_interval_sec,
        market_limit=settings.paper_scan_market_limit,
    )

    stop_event = asyncio.Event()
    _install_signal_handlers(stop_event)

    logger.info("live_headless_starting", iching_filter=False)
    runtime.start()
    runtime.set_scan_enabled(True)

    try:
        await stop_event.wait()
    finally:
        runtime.stop()
        drain_thread.stop()
        logger.info("live_headless_stopped")


def main_sync() -> None:
    asyncio.run(main())


if __name__ == "__main__":
    main_sync()
```

---

## 11. Kiểm thử

Không cần unit test mới cho file này (logic test đã covered qua `LiveTradingRuntime`).
Smoke test thủ công:

```bash
# Chạy với dry_run implicitly (paper_mode=true trong .env)
python -m src.live_trading.headless

# Kiểm tra log output có LIVE_SIGNAL_EVENT và LIVE_STATUS
# Ctrl+C → kiểm tra "live_headless_stopped" xuất hiện
```
