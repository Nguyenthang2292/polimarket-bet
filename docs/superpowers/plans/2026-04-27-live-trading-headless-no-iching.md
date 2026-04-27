# Live Trading Headless (No I-Ching Filter) — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Tạo `src/live_trading/headless.py` — standalone process chạy `LiveTradingRuntime` không có I-Ching filter, không GUI, graceful shutdown qua SIGINT/SIGTERM.

**Architecture:** File duy nhất `src/live_trading/headless.py` chứa toàn bộ logic bootstrap. `AppEventBus.drain()` được gọi mỗi 100ms bởi một daemon thread (`_DrainThread`). `LiveTradingRuntime` nhận `iching_filter=None` — đây là tham số tuỳ chọn đã hỗ trợ sẵn (không cần sửa runtime).

**Tech Stack:** Python 3.12, structlog, asyncio (signal handlers), threading, python-dotenv, `src.live_trading.runtime.LiveTradingRuntime`, `src.gui.event_bus.AppEventBus`.

---

## File Map

| File | Action | Responsibility |
|------|--------|----------------|
| `src/live_trading/headless.py` | **Tạo mới** | Toàn bộ logic: validate env, build clients, drain loop, main() |
| `tests/live_trading/test_headless.py` | **Tạo mới** | Unit tests cho `_DrainThread` và `_validate_env` |
| `pyproject.toml` | **Sửa** | Thêm script entry `live-headless` |

---

## Task 1: `_DrainThread` — daemon thread gọi bus.drain()

**Files:**
- Create: `src/live_trading/headless.py` (skeleton + `_DrainThread`)
- Test: `tests/live_trading/test_headless.py`

- [ ] **Step 1.1: Tạo test file với test cho `_DrainThread`**

```python
# tests/live_trading/test_headless.py
from __future__ import annotations

import threading
import time
from unittest.mock import MagicMock

from src.live_trading.headless import _DrainThread


def test_drain_thread_calls_drain_repeatedly():
    bus = MagicMock()
    dt = _DrainThread(bus, interval=0.02)
    dt.start()
    time.sleep(0.12)
    dt.stop()
    assert bus.drain.call_count >= 3


def test_drain_thread_stops_cleanly():
    bus = MagicMock()
    dt = _DrainThread(bus, interval=0.01)
    dt.start()
    time.sleep(0.05)
    dt.stop()
    count_after_stop = bus.drain.call_count
    time.sleep(0.05)
    # Không được gọi thêm sau khi stop
    assert bus.drain.call_count == count_after_stop


def test_drain_thread_is_daemon():
    bus = MagicMock()
    dt = _DrainThread(bus)
    dt.start()
    assert dt._thread is not None
    assert dt._thread.daemon is True
    dt.stop()
```

- [ ] **Step 1.2: Chạy test để xác nhận FAIL**

```bash
pytest tests/live_trading/test_headless.py -v
```

Expected: `ImportError: cannot import name '_DrainThread' from 'src.live_trading.headless'`

- [ ] **Step 1.3: Tạo `src/live_trading/headless.py` với skeleton + `_DrainThread`**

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

from src.gui.event_bus import AppEventBus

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
    """Daemon thread gọi AppEventBus.drain() định kỳ thay cho GUI render loop."""

    def __init__(self, bus: AppEventBus, interval: float = 0.1) -> None:
        self._bus = bus
        self._interval = max(float(interval), 0.005)
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._loop,
            daemon=True,
            name="headless-bus-drain",
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=2)
        self._thread = None

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            self._bus.drain()
            time.sleep(self._interval)
```

- [ ] **Step 1.4: Chạy test để xác nhận PASS**

```bash
pytest tests/live_trading/test_headless.py -v
```

Expected: `3 passed`

- [ ] **Step 1.5: Commit**

```bash
git add src/live_trading/headless.py tests/live_trading/test_headless.py
git commit -m "feat(live-headless): add _DrainThread + tests"
```

---

## Task 2: `_validate_env()` — kiểm tra env vars bắt buộc

**Files:**
- Modify: `src/live_trading/headless.py` (thêm `_validate_env`)
- Modify: `tests/live_trading/test_headless.py` (thêm tests)

- [ ] **Step 2.1: Thêm tests cho `_validate_env`**

Append vào `tests/live_trading/test_headless.py`:

```python
import pytest
from src.live_trading.headless import _validate_env, _REQUIRED_KEYS


def test_validate_env_passes_when_all_keys_set(monkeypatch):
    for key in _REQUIRED_KEYS:
        monkeypatch.setenv(key, "dummy_value")
    monkeypatch.setenv("GEMINI_TEXT_API_KEY", "dummy_gemini")
    _validate_env()  # không raise


def test_validate_env_raises_on_missing_polymarket_key(monkeypatch):
    for key in _REQUIRED_KEYS:
        monkeypatch.setenv(key, "dummy_value")
    monkeypatch.setenv("GEMINI_TEXT_API_KEY", "dummy_gemini")
    monkeypatch.delenv("POLYMARKET_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="POLYMARKET_API_KEY"):
        _validate_env()


def test_validate_env_raises_when_no_gemini_key(monkeypatch):
    for key in _REQUIRED_KEYS:
        monkeypatch.setenv(key, "dummy_value")
    monkeypatch.delenv("GEMINI_TEXT_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEYS", raising=False)
    with pytest.raises(RuntimeError, match="GEMINI"):
        _validate_env()


def test_validate_env_accepts_gemini_api_keys_instead(monkeypatch):
    for key in _REQUIRED_KEYS:
        monkeypatch.setenv(key, "dummy_value")
    monkeypatch.delenv("GEMINI_TEXT_API_KEY", raising=False)
    monkeypatch.setenv("GEMINI_API_KEYS", "key1,key2")
    _validate_env()  # không raise
```

- [ ] **Step 2.2: Chạy test để xác nhận FAIL**

```bash
pytest tests/live_trading/test_headless.py::test_validate_env_passes_when_all_keys_set -v
```

Expected: `ImportError: cannot import name '_validate_env'`

- [ ] **Step 2.3: Thêm `_validate_env` vào `headless.py`**

Thêm function sau class `_DrainThread`:

```python
def _validate_env() -> None:
    missing = [k for k in _REQUIRED_KEYS if not os.getenv(k, "").strip()]
    if missing:
        raise RuntimeError(
            f"Missing required environment variables: {', '.join(missing)}"
        )
    has_gemini = bool(
        os.getenv("GEMINI_TEXT_API_KEY", "").strip()
        or os.getenv("GEMINI_API_KEYS", "").strip()
    )
    if not has_gemini:
        raise RuntimeError(
            "Missing GEMINI key: set GEMINI_TEXT_API_KEY or GEMINI_API_KEYS"
        )
```

- [ ] **Step 2.4: Chạy tất cả tests để xác nhận PASS**

```bash
pytest tests/live_trading/test_headless.py -v
```

Expected: `7 passed`

- [ ] **Step 2.5: Commit**

```bash
git add src/live_trading/headless.py tests/live_trading/test_headless.py
git commit -m "feat(live-headless): add _validate_env + tests"
```

---

## Task 3: Builder functions + log callbacks

**Files:**
- Modify: `src/live_trading/headless.py` (thêm builders + log callbacks)

Không có unit tests cho phần này — đây là thin wrappers gọi thẳng clients đã được test ở nơi khác. Integration được kiểm tra ở Task 4.

- [ ] **Step 3.1: Thêm log callbacks vào `headless.py`**

```python
def _log_signal(payload: dict[str, Any] | None) -> None:
    if not payload:
        return
    logger.info(
        "headless.live_signal",
        market_id=payload.get("market_id"),
        action=payload.get("action"),
        phase=payload.get("phase"),
        confidence=payload.get("confidence_score"),
        agreement=payload.get("agreement_ratio"),
        summary=payload.get("summary"),
        success=payload.get("success"),
    )


def _log_status(payload: dict[str, Any] | None) -> None:
    if not payload:
        return
    logger.info(
        "headless.live_status",
        engine_state=payload.get("engine_state"),
        scan_state=payload.get("scan_state"),
        grok_status=payload.get("grok_status"),
        gemini_status=payload.get("gemini_status"),
    )
```

- [ ] **Step 3.2: Thêm `_build_enrichment_service()` vào `headless.py`**

```python
def _build_enrichment_service() -> Any | None:
    from src.config import settings
    from src.enrichment.data_gatherer import DataGatherer
    from src.enrichment.enrichment_service import EnrichmentService
    from src.enrichment.grok_client import GrokClient
    from src.enrichment.pytrends_adapter import PyTrendsAdapter
    from src.enrichment.serp_client import SerpApiClient
    from src.enrichment.signal_extractor import SignalExtractor
    from src.messaging.sqs import SQSPublisher

    class _NullPublisher:
        def publish(self, _event: object) -> None:
            return None

    # Ưu tiên rotating pool (GEMINI_API_KEYS), fallback single key
    gemini_client = None
    gemini_api_keys = os.getenv("GEMINI_API_KEYS", "").strip()
    gemini_single_key = str(settings.gemini_text_api_key or "").strip()

    if gemini_api_keys:
        from src.enrichment.rotating_gemini_client import RotatingGeminiClient
        gemini_client = RotatingGeminiClient.from_key_string(
            gemini_api_keys, model=str(settings.gemini_text_model)
        )
    elif gemini_single_key:
        from src.enrichment.gemini_text_client import GeminiTextClient
        gemini_client = GeminiTextClient(
            api_key=gemini_single_key,
            model=str(settings.gemini_text_model),
        )

    if gemini_client is None:
        logger.warning("headless.enrichment_service_skipped", reason="no gemini client")
        return None

    grok_client = GrokClient(
        api_key=settings.grok_api_key,
        base_url=settings.grok_base_url,
        timeout=settings.grok_timeout,
        max_retries=settings.grok_max_retries,
    )
    serp_client = SerpApiClient(
        api_key=settings.serpapi_api_key,
        max_results=settings.serpapi_max_results,
        timeout=settings.serpapi_timeout,
    )
    pytrends_adapter = PyTrendsAdapter(
        alpha_api_key=settings.google_trends_alpha_api_key,
        alpha_bearer_token=settings.google_trends_alpha_bearer_token,
    )
    data_gatherer = DataGatherer(
        serp_client=serp_client,
        grok_client=grok_client,
        pytrends_adapter=pytrends_adapter,
        gemini_client=gemini_client,
        grok_search_max_results=settings.grok_search_max_results,
        serp_min_results_for_primary=settings.serpapi_min_results_for_primary,
        serp_min_relevance_for_primary=settings.serpapi_min_relevance_for_primary,
    )
    extractor = SignalExtractor(gemini_client=gemini_client)
    return EnrichmentService(
        data_gatherer=data_gatherer,
        extractor=extractor,
        publisher=_NullPublisher(),
        table=None,
        event_bus=None,
    )
```

- [ ] **Step 3.3: Thêm `_build_dynamo_reader()` và `_build_open_orders_fetcher()` vào `headless.py`**

```python
def _build_dynamo_reader() -> Any | None:
    from src.config import settings
    try:
        from src.gui.models.dynamo_reader import DynamoReader
        return DynamoReader(
            table_prefix=settings.dynamodb_table_prefix,
            region=settings.aws_region,
            polymarket_host=settings.polymarket_host,
            polymarket_api_key=settings.polymarket_api_key,
            polymarket_api_secret=settings.polymarket_api_secret,
            polymarket_api_passphrase=settings.polymarket_api_passphrase,
            polymarket_funder_address=settings.polymarket_funder_address,
            polymarket_private_key=settings.polymarket_private_key,
            polymarket_signature_type=settings.polymarket_signature_type,
            polygon_rpc_url=settings.polygon_rpc_url,
        )
    except Exception as exc:
        logger.warning("headless.dynamo_reader_unavailable", error=str(exc))
        return None


def _build_open_orders_fetcher() -> Any | None:
    from src.config import settings
    try:
        from src.gui.models.open_orders_fetcher import OpenOrdersFetcher
        return OpenOrdersFetcher.from_runtime_settings(settings)
    except Exception as exc:
        logger.warning("headless.open_orders_fetcher_unavailable", error=str(exc))
        return None
```

- [ ] **Step 3.4: Commit**

```bash
git add src/live_trading/headless.py
git commit -m "feat(live-headless): add builder functions and log callbacks"
```

---

## Task 4: `main()` — entrypoint async + signal handlers

**Files:**
- Modify: `src/live_trading/headless.py` (thêm `_install_signal_handlers`, `main`, `main_sync`)
- Modify: `tests/live_trading/test_headless.py` (thêm integration smoke test)

- [ ] **Step 4.1: Thêm test smoke cho main() với mock runtime**

Append vào `tests/live_trading/test_headless.py`:

```python
import asyncio
from unittest.mock import AsyncMock, MagicMock, patch


def test_main_starts_and_stops_runtime(monkeypatch):
    """main() phải gọi runtime.start(), set_scan_enabled(True), rồi runtime.stop()."""
    for key in _REQUIRED_KEYS:
        monkeypatch.setenv(key, "dummy_value")
    monkeypatch.setenv("GEMINI_TEXT_API_KEY", "dummy_gemini")

    mock_runtime = MagicMock()
    mock_runtime.start = MagicMock()
    mock_runtime.stop = MagicMock()
    mock_runtime.set_scan_enabled = MagicMock()

    async def _run():
        import src.live_trading.headless as h
        # stop_event sẽ được set ngay sau khi runtime start → simulate ngắn
        original_main = h.main

        async def _patched_main():
            # Patch stop_event để set ngay lập tức
            orig_event_cls = asyncio.Event

            class _AutoSetEvent:
                def set(self): self._set = True
                def is_set(self): return getattr(self, "_set", False)
                async def wait(self): pass  # trả về ngay

            with patch("src.live_trading.headless.LiveTradingRuntime", return_value=mock_runtime), \
                 patch("src.live_trading.headless._build_enrichment_service", return_value=None), \
                 patch("src.live_trading.headless._build_dynamo_reader", return_value=None), \
                 patch("src.live_trading.headless._build_open_orders_fetcher", return_value=None), \
                 patch("asyncio.Event", return_value=_AutoSetEvent()), \
                 patch("src.live_trading.headless._install_signal_handlers"):
                await original_main()

        await _patched_main()

    asyncio.run(_run())

    mock_runtime.start.assert_called_once()
    mock_runtime.set_scan_enabled.assert_called_once_with(True)
    mock_runtime.stop.assert_called_once()
```

- [ ] **Step 4.2: Chạy test để xác nhận FAIL**

```bash
pytest tests/live_trading/test_headless.py::test_main_starts_and_stops_runtime -v
```

Expected: `ImportError: cannot import name 'main' from 'src.live_trading.headless'`

- [ ] **Step 4.3: Thêm `_install_signal_handlers`, `main()`, `main_sync()` vào `headless.py`**

```python
def _install_signal_handlers(stop_event: asyncio.Event) -> None:
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except (NotImplementedError, RuntimeError):
            # Windows không hỗ trợ add_signal_handler — dùng KeyboardInterrupt thay thế
            pass


async def main() -> None:
    load_dotenv(dotenv_path=Path(__file__).parents[2] / ".env", override=False)
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    logging.getLogger("httpx").setLevel(os.getenv("HTTPX_LOG_LEVEL", "WARNING").upper())

    _validate_env()

    from src.config import settings
    from src.live_trading.runtime import LiveTradingRuntime

    enrichment_service = _build_enrichment_service()
    dynamo_reader = _build_dynamo_reader()
    open_orders_fetcher = _build_open_orders_fetcher()
    open_position_counter = (
        open_orders_fetcher.fetch_open_order_count
        if open_orders_fetcher is not None
        else None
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

    logger.info(
        "live_headless_starting",
        iching_filter=False,
        poll_seconds=settings.paper_scan_interval_sec,
        market_limit=settings.paper_scan_market_limit,
    )
    runtime.start()
    runtime.set_scan_enabled(True)

    try:
        await stop_event.wait()
    except KeyboardInterrupt:
        pass
    finally:
        logger.info("live_headless_stopping")
        runtime.stop()
        drain_thread.stop()
        logger.info("live_headless_stopped")


def main_sync() -> None:
    asyncio.run(main())


if __name__ == "__main__":
    main_sync()
```

- [ ] **Step 4.4: Chạy tất cả tests để xác nhận PASS**

```bash
pytest tests/live_trading/test_headless.py -v
```

Expected: `8 passed`

- [ ] **Step 4.5: Commit**

```bash
git add src/live_trading/headless.py tests/live_trading/test_headless.py
git commit -m "feat(live-headless): add main() entrypoint with signal handlers"
```

---

## Task 5: Thêm script entry vào `pyproject.toml`

**Files:**
- Modify: `pyproject.toml`

- [ ] **Step 5.1: Sửa `pyproject.toml` — thêm script `live-headless`**

Tìm section `[project.scripts]` (hiện có `polimarket-gui`), thêm dòng:

```toml
[project.scripts]
polimarket-gui = "src.gui.__main__:main"
live-headless  = "src.live_trading.headless:main_sync"
```

- [ ] **Step 5.2: Cài lại package để script entry có hiệu lực**

```bash
pip install -e .
```

Expected output: `Successfully installed polimarket-bet-0.1.0`

- [ ] **Step 5.3: Xác nhận module chạy được (không crash khi thiếu env)**

```bash
python -m src.live_trading.headless 2>&1 | head -5
```

Expected: RuntimeError với message `Missing required environment variables` (không phải ImportError hay SyntaxError).

- [ ] **Step 5.4: Commit**

```bash
git add pyproject.toml
git commit -m "feat(live-headless): register live-headless script entry in pyproject.toml"
```

---

## Task 6: Smoke test thủ công (tuỳ chọn, khi có .env đầy đủ)

**Files:** Không thay đổi file nào.

- [ ] **Step 6.1: Chạy headless với paper_mode=true**

Đảm bảo `.env` có `PAPER_MODE=true` để không đặt lệnh thật.

```bash
python -m src.live_trading.headless
```

Expected log output (structlog JSON hoặc key=value):
```
live_headless_starting iching_filter=False poll_seconds=... market_limit=...
headless.live_status engine_state=RUNNING scan_state=SCANNING ...
headless.live_signal market_id=... action=SKIP phase=SKIP ...
```

- [ ] **Step 6.2: Kiểm tra graceful shutdown**

Nhấn `Ctrl+C`, kiểm tra log:
```
live_headless_stopping
live_headless_stopped
```

Process phải thoát với exit code 0 (không crash).

---

## Self-Review Checklist

**Spec coverage:**
- [x] Standalone process chạy `python -m src.live_trading.headless` → Task 5
- [x] `iching_filter=None` → Task 4, step 4.3 (`LiveTradingRuntime(iching_filter=None, ...)`)
- [x] `_DrainThread` daemon 100ms → Task 1
- [x] `_validate_env()` raise RuntimeError khi thiếu key → Task 2
- [x] Log callbacks `LIVE_SIGNAL_EVENT` + `LIVE_STATUS` → Task 3, step 3.1
- [x] `_build_enrichment_service()` với RotatingGeminiClient ưu tiên → Task 3, step 3.2
- [x] `_build_dynamo_reader()` fallback graceful → Task 3, step 3.3
- [x] `_build_open_orders_fetcher()` fallback graceful → Task 3, step 3.3
- [x] SIGINT/SIGTERM graceful shutdown → Task 4, step 4.3
- [x] `main_sync()` wrapper → Task 4, step 4.3
- [x] `pyproject.toml` script entry → Task 5

**Placeholder scan:** Không có TBD/TODO/fill-in trong bất kỳ step nào.

**Type consistency:**
- `_DrainThread.stop()` dùng `self._thread` → nhất quán từ Task 1 đến Task 4.
- `LiveTradingRuntime` constructor params (`iching_filter`, `enrichment_service`, `dynamo_reader`, `open_position_counter`, `poll_seconds`, `market_limit`) → khớp với `src/live_trading/runtime.py:165-180`.
- `open_orders_fetcher.fetch_open_order_count` → method tồn tại tại `src/gui/models/open_orders_fetcher.py:87`.
