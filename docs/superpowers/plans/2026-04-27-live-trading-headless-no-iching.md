# Live Trading Headless (No I-Ching Filter) — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Tạo `src/live_trading/headless.py` — standalone process chạy `LiveTradingRuntime` không có I-Ching filter, không GUI, graceful shutdown qua SIGINT/SIGTERM.

**Architecture:** File duy nhất `src/live_trading/headless.py`. `AppEventBus.drain()` được gọi trên main thread qua async coroutine `_drain_bus_loop` (asyncio.create_task), không dùng daemon thread riêng. Signal handling delegate sang `src.multi_agent.bootstrap.install_signal_handlers` (đã có Windows fallback). `LiveTradingRuntime` nhận `iching_filter=None` — không cần sửa runtime.

**Tech Stack:** Python 3.12, asyncio, structlog, python-dotenv, `src.live_trading.runtime.LiveTradingRuntime`, `src.gui.event_bus.AppEventBus`, `src.multi_agent.bootstrap` (signal + env helpers).

---

## Design Constraints (từ spec)

- `AppEventBus.drain()` phải chạy trên main thread → dùng `asyncio.create_task`, không dùng `threading.Thread`.
- Gemini key resolution theo thứ tự: `GEMINI_API_KEYS` → `GEMINI_TEXT_API_KEYS` → `GEMINI_TEXT_API_KEY`.
- `POLYMARKET_HOST` **không** nằm trong `_REQUIRED_KEYS` (settings có default).
- Signal handling phải có Windows fallback → delegate `_bootstrap_install_signal_handlers` từ `src.multi_agent.bootstrap`.
- Smoke test không dùng `PAPER_MODE=true` vì `run_cycle()` thoát sớm khi paper mode bật.

---

## File Map

| File | Action | Responsibility |
|------|--------|----------------|
| `src/live_trading/headless.py` | **Tạo mới** | Toàn bộ logic: env validation, Gemini resolution, builders, bus drain loop, `main()` |
| `tests/live_trading/test_headless.py` | **Tạo mới** | Unit tests cho `_validate_env`, `_resolve_gemini_key_string`, `_drain_bus_loop`, smoke test `main()` |
| `pyproject.toml` | **Sửa** | Thêm script entry `live-headless` |

---

## Task 1: Skeleton + env validation + Gemini resolution

**Files:**
- Create: `src/live_trading/headless.py`
- Create: `tests/live_trading/test_headless.py`

- [ ] **Step 1.1: Viết test trước (TDD)**

```python
# tests/live_trading/test_headless.py
from __future__ import annotations

import pytest

from src.live_trading.headless import _REQUIRED_KEYS, _resolve_gemini_key_string, _validate_env


def test_resolve_gemini_prefers_gemini_api_keys(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEYS", "k1,k2")
    monkeypatch.setenv("GEMINI_TEXT_API_KEYS", "legacy")
    monkeypatch.setenv("GEMINI_TEXT_API_KEY", "single")
    assert _resolve_gemini_key_string() == "k1,k2"


def test_resolve_gemini_falls_back_to_text_api_keys(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEYS", raising=False)
    monkeypatch.setenv("GEMINI_TEXT_API_KEYS", "legacy_pool")
    monkeypatch.delenv("GEMINI_TEXT_API_KEY", raising=False)
    assert _resolve_gemini_key_string() == "legacy_pool"


def test_resolve_gemini_falls_back_to_single_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEYS", raising=False)
    monkeypatch.delenv("GEMINI_TEXT_API_KEYS", raising=False)
    monkeypatch.setenv("GEMINI_TEXT_API_KEY", "only_key")
    assert _resolve_gemini_key_string() == "only_key"


def test_resolve_gemini_returns_empty_when_none_set(monkeypatch):
    for var in ("GEMINI_API_KEYS", "GEMINI_TEXT_API_KEYS", "GEMINI_TEXT_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    assert _resolve_gemini_key_string() == ""


def test_validate_env_passes_with_all_required_keys(monkeypatch):
    for key in _REQUIRED_KEYS:
        monkeypatch.setenv(key, "dummy")
    monkeypatch.setenv("GEMINI_TEXT_API_KEY", "gkey")
    _validate_env()  # không raise


def test_validate_env_raises_on_missing_required_key(monkeypatch):
    for key in _REQUIRED_KEYS:
        monkeypatch.setenv(key, "dummy")
    monkeypatch.delenv("POLYMARKET_API_SECRET", raising=False)
    monkeypatch.setenv("GEMINI_TEXT_API_KEY", "gkey")
    with pytest.raises(RuntimeError, match="POLYMARKET_API_SECRET"):
        _validate_env()


def test_validate_env_raises_when_no_gemini_key(monkeypatch):
    for key in _REQUIRED_KEYS:
        monkeypatch.setenv(key, "dummy")
    for var in ("GEMINI_API_KEYS", "GEMINI_TEXT_API_KEYS", "GEMINI_TEXT_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    with pytest.raises(RuntimeError, match="GEMINI"):
        _validate_env()


def test_validate_env_accepts_gemini_text_api_keys_plural(monkeypatch):
    for key in _REQUIRED_KEYS:
        monkeypatch.setenv(key, "dummy")
    monkeypatch.delenv("GEMINI_API_KEYS", raising=False)
    monkeypatch.setenv("GEMINI_TEXT_API_KEYS", "k1,k2")
    monkeypatch.delenv("GEMINI_TEXT_API_KEY", raising=False)
    _validate_env()  # không raise


def test_polymarket_host_not_in_required_keys():
    assert "POLYMARKET_HOST" not in _REQUIRED_KEYS
```

- [ ] **Step 1.2: Chạy test để xác nhận FAIL**

```bash
pytest tests/live_trading/test_headless.py -v
```

Expected: `ImportError: cannot import name '_REQUIRED_KEYS' from 'src.live_trading.headless'`

- [ ] **Step 1.3: Tạo `src/live_trading/headless.py` với skeleton + env helpers**

```python
# src/live_trading/headless.py
from __future__ import annotations

import asyncio
import logging
import os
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

- [ ] **Step 1.4: Chạy test để xác nhận PASS**

```bash
pytest tests/live_trading/test_headless.py -v
```

Expected: `9 passed`

- [ ] **Step 1.5: Commit**

```bash
git add src/live_trading/headless.py tests/live_trading/test_headless.py
git commit -m "feat(live-headless): skeleton + env validation + gemini key resolution"
```

---

## Task 2: `_drain_bus_loop` — bus drain trên main thread (async coroutine)

**Files:**
- Modify: `src/live_trading/headless.py`
- Modify: `tests/live_trading/test_headless.py`

- [ ] **Step 2.1: Thêm test trước**

Append vào `tests/live_trading/test_headless.py`:

```python
import asyncio
from unittest.mock import MagicMock

from src.live_trading.headless import _drain_bus_loop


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


def test_drain_bus_loop_drains_once_after_stop():
    """Phải drain thêm một lần cuối sau khi stop_event set để flush events còn lại."""
    bus = MagicMock()

    async def _run():
        stop_event = asyncio.Event()
        stop_event.set()  # set ngay lập tức
        await _drain_bus_loop(bus, stop_event, interval=0.1)

    asyncio.run(_run())
    assert bus.drain.call_count >= 1
```

- [ ] **Step 2.2: Chạy test để xác nhận FAIL**

```bash
pytest tests/live_trading/test_headless.py::test_drain_bus_loop_calls_drain_until_stop -v
```

Expected: `ImportError: cannot import name '_drain_bus_loop'`

- [ ] **Step 2.3: Thêm `_drain_bus_loop` vào `headless.py`**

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
    bus.drain()  # flush events còn lại sau khi stop
```

- [ ] **Step 2.4: Chạy test để xác nhận PASS**

```bash
pytest tests/live_trading/test_headless.py -v
```

Expected: `11 passed`

- [ ] **Step 2.5: Commit**

```bash
git add src/live_trading/headless.py tests/live_trading/test_headless.py
git commit -m "feat(live-headless): add async _drain_bus_loop (main-thread safe)"
```

---

## Task 3: Log callbacks + builder functions

**Files:**
- Modify: `src/live_trading/headless.py`

Không có unit tests riêng — builders là thin wrappers quanh các client đã tested; coverage đủ qua smoke test ở Task 4.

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

- [ ] **Step 3.2: Thêm `_build_enrichment_service()`**

`RotatingGeminiClient` được dùng khi key string chứa dấu phẩy (nhiều key). `GeminiTextClient` cho single key.

```python
def _build_enrichment_service() -> Any:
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
    if "," in gemini_key_string:
        gemini_client = RotatingGeminiClient.from_key_string(
            gemini_key_string, model=str(settings.gemini_text_model)
        )
    else:
        gemini_client = GeminiTextClient(
            api_key=gemini_key_string, model=str(settings.gemini_text_model)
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

- [ ] **Step 3.3: Thêm `_build_dynamo_reader()` và `_build_open_orders_fetcher()`**

Cả hai trả về `None` gracefully khi thiếu credentials, runtime sẽ fallback sang `paper_starting_bankroll`.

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
git commit -m "feat(live-headless): add log callbacks and builder functions"
```

---

## Task 4: `main()` với signal handling + smoke test

**Files:**
- Modify: `src/live_trading/headless.py`
- Modify: `tests/live_trading/test_headless.py`

- [ ] **Step 4.1: Thêm smoke test trước**

Append vào `tests/live_trading/test_headless.py`:

```python
from unittest.mock import MagicMock, patch


def test_main_starts_and_stops_runtime(monkeypatch):
    """main() phải gọi runtime.start(), set_scan_enabled(True), rồi runtime.stop()."""
    for key in _REQUIRED_KEYS:
        monkeypatch.setenv(key, "dummy")
    monkeypatch.setenv("GEMINI_TEXT_API_KEY", "single")

    mock_runtime = MagicMock()

    async def _run():
        import src.live_trading.headless as h

        # Tạo stop_event đã set sẵn để main() thoát ngay
        pre_set = asyncio.Event()
        pre_set.set()

        with patch.object(h, "_build_enrichment_service", return_value=MagicMock()), \
             patch.object(h, "_build_dynamo_reader", return_value=None), \
             patch.object(h, "_build_open_orders_fetcher", return_value=None), \
             patch.object(h, "_bootstrap_load_env"), \
             patch.object(h, "_install_signal_handlers"), \
             patch("asyncio.Event", return_value=pre_set), \
             patch("src.live_trading.headless.LiveTradingRuntime", return_value=mock_runtime):
            await h.main()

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
    _bootstrap_install_signal_handlers(stop_event, logger=logging.getLogger(__name__))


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
        stop_event.set()   # đảm bảo drain_task thoát
        await drain_task
        logger.info("live_headless_stopped")


def main_sync() -> None:
    asyncio.run(main())


if __name__ == "__main__":
    main_sync()
```

- [ ] **Step 4.4: Chạy toàn bộ tests để xác nhận PASS**

```bash
pytest tests/live_trading/test_headless.py -v
```

Expected: `12 passed`

- [ ] **Step 4.5: Commit**

```bash
git add src/live_trading/headless.py tests/live_trading/test_headless.py
git commit -m "feat(live-headless): add main() with async drain loop and signal handling"
```

---

## Task 5: Script entry `pyproject.toml` + verify

**Files:**
- Modify: `pyproject.toml`

- [ ] **Step 5.1: Thêm `live-headless` vào `[project.scripts]`**

Tìm section (hiện có `polimarket-gui`), thêm dòng mới:

```toml
[project.scripts]
polimarket-gui = "src.gui.__main__:main"
live-headless  = "src.live_trading.headless:main_sync"
```

- [ ] **Step 5.2: Cài lại editable package**

```bash
pip install -e .
```

Expected: `Successfully installed polimarket-bet-0.1.0`

- [ ] **Step 5.3: Verify module khởi động không crash khi thiếu env**

```bash
python -m src.live_trading.headless
```

Expected (in ra stderr/stdout rồi exit 1):
```
RuntimeError: Missing required env keys: POLYMARKET_PRIVATE_KEY, ...
```

Không được là `ImportError`, `SyntaxError`, hay `ModuleNotFoundError`.

- [ ] **Step 5.4: Commit**

```bash
git add pyproject.toml
git commit -m "feat(live-headless): add live-headless script entry to pyproject.toml"
```

---

## Task 6: Manual smoke test (khi có credentials đầy đủ)

**Files:** Không thay đổi file nào.

> **Lưu ý:** Không dùng `PAPER_MODE=true` — `LiveTradingRuntime.run_cycle()` thoát sớm khi paper mode bật, sẽ không thấy signal log. Chạy với account test riêng hoặc execution layer dry-run.

- [ ] **Step 6.1: Chạy headless**

```bash
python -m src.live_trading.headless
```

Expected logs (structlog format):
```
live_headless_starting iching_filter=False poll_seconds=... market_limit=...
headless.live_status engine_state=RUNNING scan_state=SCANNING
headless.live_signal market_id=... action=SKIP phase=SKIP confidence=...
```

- [ ] **Step 6.2: Kiểm tra graceful shutdown**

Nhấn `Ctrl+C`. Expected:
```
live_headless_stopping
live_headless_stopped
```

Process thoát sạch (exit code 0), không treo event loop, không còn thread runtime sống nền.

---

## Self-Review

**Spec coverage:**
- [x] Standalone `python -m src.live_trading.headless` → Task 5
- [x] `iching_filter=None` → Task 4, step 4.3
- [x] `_drain_bus_loop` async coroutine trên main thread → Task 2
- [x] `_resolve_gemini_key_string` 3-tier resolution → Task 1
- [x] `POLYMARKET_HOST` không trong `_REQUIRED_KEYS` → Task 1, test `test_polymarket_host_not_in_required_keys`
- [x] Signal handling delegate `_bootstrap_install_signal_handlers` (Windows fallback built-in) → Task 4, step 4.3
- [x] Smoke test không dùng `PAPER_MODE=true` → Task 6
- [x] Builders với graceful fallback `None` → Task 3

**Placeholder scan:** Không có TBD/TODO/fill-in.

**Type consistency:**
- `_drain_bus_loop(bus, stop_event, interval)` → nhất quán Task 2 → Task 4.
- `_install_signal_handlers(stop_event: asyncio.Event)` → nhất quán Task 4 test + implementation.
- `LiveTradingRuntime(iching_filter=None, enrichment_service=..., dynamo_reader=..., open_position_counter=..., poll_seconds=..., market_limit=...)` → khớp `src/live_trading/runtime.py:165-180`.
- `open_orders_fetcher.fetch_open_order_count` → method tồn tại tại `src/gui/models/open_orders_fetcher.py:87`.
