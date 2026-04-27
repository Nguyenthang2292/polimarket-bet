# Live Trading Headless (No I-Ching Filter) — Implementation Plan

**Goal:** Tạo `src/live_trading/headless.py` để chạy `LiveTradingRuntime` ở chế độ headless, không GUI, không I-Ching filter, graceful shutdown qua `SIGINT`/`SIGTERM`.

**Architecture:** Không dùng thread riêng để gọi `AppEventBus.drain()`. `AppEventBus` hiện ghi rõ `drain()` phải chạy ở main thread, nên headless runner sẽ tạo một `asyncio` background task gọi `bus.drain()` mỗi `100ms`. `LiveTradingRuntime` vẫn được reuse nguyên trạng với `iching_filter=None`.

**Tech Stack:** Python 3.12, `asyncio`, `structlog`, `python-dotenv`, `src.live_trading.runtime.LiveTradingRuntime`, `src.gui.event_bus.AppEventBus`, và reuse helper từ `src.multi_agent.bootstrap` cho env/signal handling.

---

## Design Constraints

- `AppEventBus.drain()` phải chạy ở main thread theo contract hiện tại.
- `LiveTradingRuntime` sẽ tự fallback sang `_build_default_enrichment_service()` nếu `enrichment_service=None`, nên headless bootstrap không được ngầm trả `None` khi mục tiêu là disable enrichment.
- `POLYMARKET_HOST` không cần coi là required env vì `settings` đã có default.
- Gemini key resolution phải hỗ trợ thứ tự: `GEMINI_API_KEYS` → `GEMINI_TEXT_API_KEYS` → `GEMINI_TEXT_API_KEY`.
- Signal handling trên Windows phải có fallback `signal.signal(...)`, không chỉ `pass`.
- Smoke test không dùng `PAPER_MODE=true` để kiểm live runtime path, vì `LiveTradingRuntime.run_cycle()` thoát sớm khi `paper_mode` bật.

---

## File Map

| File | Action | Responsibility |
|------|--------|----------------|
| `src/live_trading/headless.py` | **Tạo mới** | Bootstrap headless runtime, env validation, builders, bus drain loop, `main()` |
| `tests/live_trading/test_headless.py` | **Tạo mới** | Unit tests cho env validation, bus drain loop, signal/bootstrap behavior |
| `pyproject.toml` | **Sửa** | Thêm script entry `live-headless` |

---

## Task 1: Bootstrap helpers và env contract

**Files:**
- Create: `src/live_trading/headless.py`
- Test: `tests/live_trading/test_headless.py`

- [ ] **Step 1.1: Tạo skeleton `headless.py` với constants và helper reuse**

```python
from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path
from typing import Any

import structlog

from src.gui.event_bus import AppEventBus
from src.multi_agent.bootstrap import (
    install_signal_handlers as _bootstrap_install_signal_handlers,
    load_env as _bootstrap_load_env,
)

logger = structlog.get_logger()

_REQUIRED_KEYS: tuple[str, ...] = (
    "POLYMARKET_PRIVATE_KEY",
    "POLYMARKET_API_KEY",
    "POLYMARKET_API_SECRET",
    "POLYMARKET_API_PASSPHRASE",
    "POLYMARKET_FUNDER_ADDRESS",
    "GROK_API_KEY",
)
```

- [ ] **Step 1.2: Thêm `_resolve_gemini_key_string()` và `_validate_env()`**

```python
def _resolve_gemini_key_string() -> str:
    for var in ("GEMINI_API_KEYS", "GEMINI_TEXT_API_KEYS", "GEMINI_TEXT_API_KEY"):
        value = str(os.getenv(var, "")).strip()
        if value:
            return value
    return ""


def _validate_env() -> None:
    missing = [key for key in _REQUIRED_KEYS if not str(os.getenv(key, "")).strip()]
    if missing:
        raise RuntimeError(f"Missing required env keys: {', '.join(missing)}")
    if not _resolve_gemini_key_string():
        raise RuntimeError(
            "Missing Gemini key: set GEMINI_API_KEYS, GEMINI_TEXT_API_KEYS, or GEMINI_TEXT_API_KEY"
        )
```

- [ ] **Step 1.3: Thêm tests cho env validation**

```python
import pytest

from src.live_trading.headless import _REQUIRED_KEYS, _resolve_gemini_key_string, _validate_env


def test_resolve_gemini_key_string_prefers_gemini_api_keys(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEYS", "k1,k2")
    monkeypatch.setenv("GEMINI_TEXT_API_KEYS", "legacy")
    monkeypatch.setenv("GEMINI_TEXT_API_KEY", "single")
    assert _resolve_gemini_key_string() == "k1,k2"


def test_validate_env_accepts_legacy_gemini_text_api_keys(monkeypatch):
    for key in _REQUIRED_KEYS:
        monkeypatch.setenv(key, "dummy")
    monkeypatch.setenv("GEMINI_TEXT_API_KEYS", "k1,k2")
    _validate_env()


def test_validate_env_raises_when_missing_polymarket_secret(monkeypatch):
    for key in _REQUIRED_KEYS:
        monkeypatch.setenv(key, "dummy")
    monkeypatch.delenv("POLYMARKET_API_SECRET", raising=False)
    monkeypatch.setenv("GEMINI_TEXT_API_KEY", "single")
    with pytest.raises(RuntimeError, match="POLYMARKET_API_SECRET"):
        _validate_env()
```

- [ ] **Step 1.4: Chạy test**

```bash
pytest tests/live_trading/test_headless.py -v
```

Expected: các test env pass, chưa cần runtime integration.

---

## Task 2: Bus drain loop chạy trên main thread

**Files:**
- Modify: `src/live_trading/headless.py`
- Modify: `tests/live_trading/test_headless.py`

- [ ] **Step 2.1: Thêm async bus drain loop**

```python
async def _drain_bus_loop(
    bus: AppEventBus,
    stop_event: asyncio.Event,
    interval: float = 0.1,
) -> None:
    delay = max(float(interval), 0.01)
    while not stop_event.is_set():
        bus.drain()
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=delay)
        except TimeoutError:
            continue
    bus.drain()
```

- [ ] **Step 2.2: Thêm test cho bus drain loop**

```python
import asyncio
from unittest.mock import MagicMock


def test_drain_bus_loop_calls_drain_until_stop():
    bus = MagicMock()

    async def _run():
        stop_event = asyncio.Event()

        async def _stop_soon():
            await asyncio.sleep(0.05)
            stop_event.set()

        await asyncio.gather(
            _drain_bus_loop(bus, stop_event, interval=0.01),
            _stop_soon(),
        )

    asyncio.run(_run())
    assert bus.drain.call_count >= 3
```

- [ ] **Step 2.3: Chạy test**

```bash
pytest tests/live_trading/test_headless.py -v
```

Expected: test loop pass mà không cần thread riêng.

---

## Task 3: Builders và log callbacks

**Files:**
- Modify: `src/live_trading/headless.py`

- [ ] **Step 3.1: Thêm log callbacks**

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

- [ ] **Step 3.2: Thêm `_build_enrichment_service()` không fail-open ngầm**

```python
def _build_enrichment_service():
    from src.config import settings
    from src.enrichment.data_gatherer import DataGatherer
    from src.enrichment.enrichment_service import EnrichmentService
    from src.enrichment.gemini_text_client import GeminiTextClient
    from src.enrichment.grok_client import GrokClient
    from src.enrichment.pytrends_adapter import PyTrendsAdapter
    from src.enrichment.rotating_gemini_client import RotatingGeminiClient
    from src.enrichment.serp_client import SerpApiClient
    from src.enrichment.signal_extractor import SignalExtractor

    class _NullPublisher:
        def publish(self, _event: object) -> None:
            return None

    gemini_key_string = _resolve_gemini_key_string()
    gemini_client = (
        RotatingGeminiClient.from_key_string(gemini_key_string, model=str(settings.gemini_text_model))
        if "," in gemini_key_string
        else GeminiTextClient(api_key=gemini_key_string, model=str(settings.gemini_text_model))
    )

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

- [ ] **Step 3.3: Thêm optional builders cho Dynamo/OpenOrders**

```python
def _build_dynamo_reader():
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


def _build_open_orders_fetcher():
    from src.config import settings
    try:
        from src.gui.models.open_orders_fetcher import OpenOrdersFetcher
        return OpenOrdersFetcher.from_runtime_settings(settings)
    except Exception as exc:
        logger.warning("headless.open_orders_fetcher_unavailable", error=str(exc))
        return None
```

- [ ] **Step 3.4: Không thêm test chi tiết cho thin wrappers**

Lý do: phần này chủ yếu compose object đã có coverage nơi khác; chỉ cần integration test ở Task 4.

---

## Task 4: `main()` với signal handling đúng contract

**Files:**
- Modify: `src/live_trading/headless.py`
- Modify: `tests/live_trading/test_headless.py`

- [ ] **Step 4.1: Thêm wrapper signal handlers**

```python
def _install_signal_handlers(stop_event: asyncio.Event) -> None:
    _bootstrap_install_signal_handlers(stop_event, logger=logging.getLogger(__name__))
```

- [ ] **Step 4.2: Thêm `main()` và `main_sync()`**

```python
async def main() -> None:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    logging.getLogger("httpx").setLevel(os.getenv("HTTPX_LOG_LEVEL", "WARNING").upper())

    _bootstrap_load_env()
    _validate_env()

    from src.config import settings
    from src.live_trading.runtime import LiveTradingRuntime

    bus = AppEventBus()
    bus.subscribe("LIVE_SIGNAL_EVENT", _log_signal)
    bus.subscribe("LIVE_STATUS", _log_status)

    enrichment_service = _build_enrichment_service()
    dynamo_reader = _build_dynamo_reader()
    open_orders_fetcher = _build_open_orders_fetcher()
    open_position_counter = (
        open_orders_fetcher.fetch_open_order_count
        if open_orders_fetcher is not None
        else None
    )

    stop_event = asyncio.Event()
    _install_signal_handlers(stop_event)
    drain_task = asyncio.create_task(_drain_bus_loop(bus, stop_event))

    runtime = LiveTradingRuntime(
        bus=bus,
        iching_filter=None,
        enrichment_service=enrichment_service,
        dynamo_reader=dynamo_reader,
        open_position_counter=open_position_counter,
        poll_seconds=settings.paper_scan_interval_sec,
        market_limit=settings.paper_scan_market_limit,
    )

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
    finally:
        logger.info("live_headless_stopping")
        runtime.stop()
        stop_event.set()
        await drain_task
        logger.info("live_headless_stopped")


def main_sync() -> None:
    asyncio.run(main())


if __name__ == "__main__":
    main_sync()
```

- [ ] **Step 4.3: Thêm smoke test cho `main()` bằng dependency patching đúng chỗ**

```python
import asyncio
from unittest.mock import MagicMock, patch


def test_main_starts_and_stops_runtime(monkeypatch):
    for key in _REQUIRED_KEYS:
        monkeypatch.setenv(key, "dummy")
    monkeypatch.setenv("GEMINI_TEXT_API_KEY", "single")

    mock_runtime = MagicMock()

    async def _run():
        import src.live_trading.headless as h

        stop_event = asyncio.Event()
        stop_event.set()

        with patch.object(h, "_build_enrichment_service", return_value=object()), \
             patch.object(h, "_build_dynamo_reader", return_value=None), \
             patch.object(h, "_build_open_orders_fetcher", return_value=None), \
             patch.object(h, "_install_signal_handlers"), \
             patch.object(h.asyncio, "Event", side_effect=[stop_event]), \
             patch("src.live_trading.runtime.LiveTradingRuntime", return_value=mock_runtime):
            await h.main()

    asyncio.run(_run())

    mock_runtime.start.assert_called_once()
    mock_runtime.set_scan_enabled.assert_called_once_with(True)
    mock_runtime.stop.assert_called_once()
```

- [ ] **Step 4.4: Chạy test**

```bash
pytest tests/live_trading/test_headless.py -v
```

Expected: các test headless pass mà không cần patch import-local sai symbol.

---

## Task 5: Script entry và command verification

**Files:**
- Modify: `pyproject.toml`

- [ ] **Step 5.1: Thêm script entry**

```toml
[project.scripts]
polimarket-gui = "src.gui.__main__:main"
live-headless = "src.live_trading.headless:main_sync"
```

- [ ] **Step 5.2: Cài lại editable package**

```bash
pip install -e .
```

- [ ] **Step 5.3: Verify module bootstrap trong PowerShell**

```powershell
python -m src.live_trading.headless
```

Expected khi thiếu env: `RuntimeError: Missing required env keys: ...` hoặc lỗi Gemini key tương ứng; không được là `ImportError` hay `SyntaxError`.

---

## Task 6: Manual smoke test đúng live path

**Files:** Không thay đổi file nào.

- [ ] **Step 6.1: Chuẩn bị môi trường không đặt lệnh thật**

Không dùng `PAPER_MODE=true`, vì live runtime sẽ thoát sớm. Thay vào đó cần một cơ chế execution-safe rõ ràng trước khi chạy thật, ví dụ:
- cấu hình account test riêng;
- hoặc patch execution layer / dry-run execution gateway trước khi bật smoke test;
- hoặc chạy ở môi trường cô lập với credential không có quyền thực thi.

- [ ] **Step 6.2: Chạy headless**

```powershell
python -m src.live_trading.headless
```

Expected logs:

```text
live_headless_starting iching_filter=False poll_seconds=... market_limit=...
headless.live_status engine_state=RUNNING scan_state=SCANNING ...
headless.live_signal market_id=... action=SKIP phase=SKIP ...
```

- [ ] **Step 6.3: Kiểm tra graceful shutdown**

Nhấn `Ctrl+C`, kỳ vọng:

```text
live_headless_stopping
live_headless_stopped
```

Process phải thoát sạch, không treo event loop, không để lại thread runtime sống nền.

---

## Self-Review Checklist

- [x] Không còn lệch contract `AppEventBus.drain()` main-thread only.
- [x] Không còn thiết kế `enrichment_service=None` nhưng kỳ vọng runtime không fallback.
- [x] Gemini env contract khớp thực tế repo hơn (`GEMINI_API_KEYS`, `GEMINI_TEXT_API_KEYS`, `GEMINI_TEXT_API_KEY`).
- [x] Signal handling reuse helper đã có fallback Windows.
- [x] Smoke test không còn dựa vào `PAPER_MODE=true` cho live path.
- [x] Command verify phù hợp PowerShell hiện tại.
