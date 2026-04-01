# Design: Colored Console Logging

**Date:** 2026-04-01
**Status:** Approved — Ready for Implementation
**File đích:** `src/observability/logging_setup.py`

---

## 1. Bối cảnh & Vấn đề

Hệ thống hiện tại dùng `structlog` với `JSONRenderer` — toàn bộ log ra terminal ở dạng JSON một dòng, rất khó đọc khi phát triển:

```
{"level": "info", "timestamp": "2026-04-01T10:00:00Z", "event": "poller started", "logger": "poller"}
{"level": "error", "timestamp": "2026-04-01T10:00:01Z", "event": "order failed", "error": "timeout"}
```

Mục tiêu: thêm màu sắc và format dễ đọc trên **terminal**, giữ nguyên JSON cho **CI/production**.

---

## 2. Phạm vi

| Thành phần | Thay đổi |
|---|---|
| `src/observability/logging_setup.py` | ✅ Sửa |
| `src/gui/models/log_capture.py` | ❌ Giữ nguyên |
| 37 file dùng `logger.info/error/...` | ❌ Giữ nguyên |
| GUI log panel (Dear PyGui) | ❌ Giữ nguyên |
| Dependencies (`pyproject.toml`) | ❌ Không thêm mới |

---

## 3. Thiết kế

### 3.1 — Auto-detect môi trường

Dùng `sys.stdout.isatty()` để phân biệt:

```
sys.stdout.isatty() == True   →  Terminal thật  →  ConsoleRenderer (có màu)
sys.stdout.isatty() == False  →  CI / pipe / redirect  →  JSONRenderer (như cũ)
```

Không cần biến môi trường, không cần config thêm.

---

### 3.2 — Processor chain

#### Terminal (TTY) — ConsoleRenderer

```
merge_contextvars
  → add_log_level
  → TimeStamper(fmt="iso")
  → StackInfoRenderer()       ← render stack traces đẹp
  → format_exc_info           ← format exceptions
  → ConsoleRenderer(...)      ← in màu ra stdout
```

#### CI / Production (non-TTY) — JSONRenderer (không đổi)

```
merge_contextvars
  → add_log_level
  → TimeStamper(fmt="iso")
  → JSONRenderer()
```

> `LogCapture` của GUI inject processor của nó ở **đầu chain** (vị trí 0) khi `install()` được gọi — hoàn toàn độc lập với renderer cuối chain, nên không bị ảnh hưởng.

---

### 3.3 — Bảng màu (level_styles)

| Level | ANSI Code | Hiển thị |
|---|---|---|
| `debug` | `\033[37m` | Xám nhạt |
| `info` | `\033[32m` | Xanh lá |
| `warning` | `\033[33m` | Vàng |
| `error` | `\033[31m` | Đỏ |
| `critical` | `\033[1m\033[97m\033[41m` | **Bold · Trắng · Nền đỏ** |

`critical` dùng background đỏ để nổi bật hơn hẳn `error`, tránh bỏ sót trong luồng log dày.

---

### 3.4 — Output mẫu (terminal)

```
2026-04-01T10:00:00.123456Z [info     ] poller: poller started
2026-04-01T10:00:01.456789Z [warning  ] executor: retrying order  attempt=2
2026-04-01T10:00:02.789012Z [error    ] executor: order failed    error=timeout market_id=MKT-42
2026-04-01T10:00:03.001234Z [critical ] kill_switch: KILL SWITCH TRIGGERED  reason=max_drawdown
```

*(màu được render trong terminal, file này chỉ hiển thị text)*

---

## 4. Implementation

### Trước (hiện tại)

```python
# src/observability/logging_setup.py
from __future__ import annotations

import logging
import structlog
from src.config import settings


def configure_logging() -> None:
    level = getattr(logging, settings.log_level.upper(), logging.INFO)
    logging.basicConfig(level=level)

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        logger_factory=structlog.PrintLoggerFactory(),
    )
```

### Sau (thiết kế mới)

```python
# src/observability/logging_setup.py
from __future__ import annotations

import logging
import sys
from typing import Any

import structlog

from src.config import settings

# ANSI color codes cho từng log level
_LEVEL_STYLES: dict[str, str] = {
    "debug":    "\033[37m",              # xám nhạt
    "info":     "\033[32m",              # xanh lá
    "warning":  "\033[33m",              # vàng
    "error":    "\033[31m",              # đỏ
    "critical": "\033[1m\033[97m\033[41m",  # bold · trắng · nền đỏ
}


def _is_tty() -> bool:
    """Trả về True khi stdout là terminal thật (không phải pipe/CI/redirect)."""
    return hasattr(sys.stdout, "isatty") and sys.stdout.isatty()


def _build_processors(use_console: bool) -> list[Any]:
    """Xây dựng processor chain phù hợp với môi trường."""
    base = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso"),
    ]
    if use_console:
        return [
            *base,
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.dev.ConsoleRenderer(level_styles=_LEVEL_STYLES),
        ]
    return [
        *base,
        structlog.processors.JSONRenderer(),
    ]


def configure_logging() -> None:
    level = getattr(logging, settings.log_level.upper(), logging.INFO)
    logging.basicConfig(level=level)

    structlog.configure(
        processors=_build_processors(use_console=_is_tty()),
        wrapper_class=structlog.make_filtering_bound_logger(level),
        logger_factory=structlog.PrintLoggerFactory(),
    )
```

---

## 5. Decision Log

| # | Quyết định | Lựa chọn khác | Lý do chọn |
|---|---|---|---|
| 1 | Chỉ áp dụng cho terminal | GUI + terminal | GUI có log panel riêng, thêm màu vào GUI là task khác biệt |
| 2 | `ConsoleRenderer` thay JSON | JSON có màu ANSI | Human-readable dễ đọc hơn nhiều, JSON dùng cho machine parsing |
| 3 | Bảng màu mặc định structlog + CRITICAL background | Custom hoàn toàn | Mặc định đã được thiết kế tốt, chỉ tăng cường CRITICAL |
| 4 | Timestamp ISO đầy đủ | Chỉ giờ:phút:giây | Nhất quán với log format hiện tại, dễ correlate với production |
| 5 | Auto-detect `isatty()` | Env var `LOG_FORMAT` | Zero-config, hoạt động đúng tự động ở mọi môi trường |
| 6 | Không thêm dependency | `colorama`, `rich`, `loguru` | `structlog.dev.ConsoleRenderer` đã đủ, tránh phình dependency |

---

## 6. Rủi ro & Biện pháp

| Rủi ro | Khả năng | Biện pháp |
|---|---|---|
| Windows terminal không hỗ trợ ANSI | Thấp (Win10+ OK) | structlog tự handle, fallback gracefully |
| `LogCapture` bị ảnh hưởng | Không | Processor của LogCapture inject ở vị trí 0, độc lập với renderer |
| Tests assert JSON format | Cần kiểm tra | Tests chạy không phải TTY → vẫn dùng JSONRenderer |

---

## 7. Test Plan

- [ ] Chạy `python main.py` trên terminal → log có màu, format đẹp
- [ ] Chạy `python main.py | cat` (pipe) → log vẫn ra JSON
- [ ] Chạy pytest → log ra JSON (không có ANSI codes làm rác output)
- [ ] Kiểm tra `[critical]` có background đỏ nổi bật
- [ ] Kiểm tra exception traceback hiển thị đúng với `format_exc_info`
