from __future__ import annotations

import logging
import sys
from typing import Any

import structlog

from src.config import settings


_LEVEL_STYLES: dict[str, str] = {
    "debug": "\033[37m",
    "info": "\033[32m",
    "warning": "\033[33m",
    "error": "\033[31m",
    "critical": "\033[1m\033[97m\033[41m",
}


def _is_tty() -> bool:
    return hasattr(sys.stdout, "isatty") and sys.stdout.isatty()


def _build_processors(use_console: bool) -> list[Any]:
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
    logging.getLogger("httpx").setLevel(logging.WARNING)

    structlog.configure(
        processors=_build_processors(use_console=_is_tty()),
        wrapper_class=structlog.make_filtering_bound_logger(level),
        logger_factory=structlog.PrintLoggerFactory(),
    )
