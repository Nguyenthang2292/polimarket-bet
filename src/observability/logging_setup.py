from __future__ import annotations

import logging
import re
import sys
import traceback
from collections.abc import MutableMapping
from typing import Any

import structlog

from src.config import settings


# ---------------------------------------------------------------------------
# ANSI palette
# ---------------------------------------------------------------------------
_LEVEL_STYLES: dict[str, str] = {
    "debug":    "\033[37m",
    "info":     "\033[32m",
    "warning":  "\033[33m",
    "error":    "\033[31m",
    "critical": "\033[1m\033[97m\033[41m",
}

_DIM      = "\033[2m"
_CYAN     = "\033[36m"
_AMBER    = "\033[33m"
_RESET    = "\033[0m"

# Semantic value colors
_GREEN_B  = "\033[92m"   # PASS, UP, True  — positive outcome
_RED_B    = "\033[91m"   # BLOCK, DOWN     — negative / rejected
_YELLOW_B = "\033[93m"   # SKIP, [TAG]     — neutral / informational
_CYAN_B   = "\033[96m"   # numeric values
_PURPLE_B = "\033[95m"   # symbol identifiers  e.g. BTC/USDT, bybit:ETH/USDT
_GRAY     = "\033[90m"   # False, low-emphasis


# Keyword → color for value fields
_VALUE_COLORS: dict[str, str] = {
    # gate outcomes
    "PASS":  _GREEN_B,
    "BLOCK": _RED_B,
    "SKIP":  _YELLOW_B,
    # direction
    "UP":    _GREEN_B,
    "DOWN":  _RED_B,
    # Python booleans (repr style from structlog)
    "True":  _GREEN_B,
    "False": _GRAY,
    # raw string booleans (from % format strings: ml_enabled=true)
    "true":  _GREEN_B,
    "false": _GRAY,
}

# Pre-compiled regex patterns
_KV_RE    = re.compile(r"(\b\w+)(=)(\S+)")
_TAG_RE   = re.compile(r"(\[[A-Z0-9]+\])")
_FLOAT_RE = re.compile(r"^-?\d+\.\d+$")
_INT_RE   = re.compile(r"^-?\d+$")


# Third-party loggers de-emphasized to WARNING to reduce noise.
_THIRD_PARTY_LOGGERS: tuple[str, ...] = (
    "httpx",
    "urllib3",
    "asyncio",
    "websockets",
    "apscheduler",
)


def _color_value(value: str) -> str:
    """
    Return *value* wrapped in its semantic ANSI color code.
    Priority order: keyword match → symbol (contains /) → numeric → plain.
    """
    if value in _VALUE_COLORS:
        return f"{_VALUE_COLORS[value]}{value}{_RESET}"
    if "/" in value:           # trading symbol, e.g. BTC/USDT or bybit:ETH/USDT
        return f"{_PURPLE_B}{value}{_RESET}"
    if _FLOAT_RE.match(value):
        return f"{_CYAN_B}{value}{_RESET}"
    if _INT_RE.match(value):
        return f"{_CYAN_B}{value}{_RESET}"
    return value               # plain — no color applied


def _colorize_inline(text: str) -> str:
    """
    Apply semantic coloring to an event string that contains inline
    key=value pairs and [TAG] markers (common pattern in BTCA log messages).

    Substitution order:
      1. key=value  — key gets amber, value gets semantic color
      2. [TAG]      — applied after KV so inserted ANSI codes don't interfere
    """
    text = _KV_RE.sub(
        lambda m: f"{_AMBER}{m.group(1)}{_RESET}={_color_value(m.group(3))}",
        text,
    )
    text = _TAG_RE.sub(lambda m: f"{_YELLOW_B}{m.group(1)}{_RESET}", text)
    return text


class _LineRenderer:
    """
    Renders event_dict in the design-spec format (D2):
        time  level     logger                        message  [key=val ...]

    Applies semantic inline coloring to both the event message text and any
    extra structlog key=value pairs.
    """

    def __call__(
        self,
        _logger: Any,
        _method: str,
        event_dict: MutableMapping[str, Any],
    ) -> str:
        timestamp   = event_dict.pop("timestamp", "")
        level       = event_dict.pop("level", "").upper()
        logger_name = event_dict.pop("logger", "")
        event       = str(event_dict.pop("event", ""))
        exc_info    = event_dict.pop("exc_info", None)
        stack_info  = event_dict.pop("stack_info", None)

        level_color   = _LEVEL_STYLES.get(level.lower(), "")
        colored_event = _colorize_inline(event)

        extra = "  ".join(
            f"{_AMBER}{k}{_RESET}={_color_value(str(v))}"
            for k, v in sorted(event_dict.items())
        )

        line = (
            f"{_DIM}{timestamp}{_RESET}  "
            f"{level_color}{level:<8}{_RESET}  "
            f"{_CYAN}{logger_name:<28}{_RESET}  "
            f"{colored_event}"
        )
        if extra:
            line = f"{line}  {extra}"
        if exc_info is not None and exc_info is not False:
            line = f"{line}\n{self._format_exc(exc_info)}"
        if stack_info:
            line = f"{line}\n{stack_info}"
        return line

    @staticmethod
    def _format_exc(exc_info: Any) -> str:
        if isinstance(exc_info, BaseException):
            lines = traceback.format_exception(
                type(exc_info), exc_info, exc_info.__traceback__
            )
        elif isinstance(exc_info, tuple):
            lines = traceback.format_exception(*exc_info)
        else:
            lines = traceback.format_exception(*sys.exc_info())
        return "".join(lines).rstrip()


def _shared_processors() -> list[Any]:
    """
    Processor chain shared between structlog records and foreign (stdlib) records.
    Used both in structlog.configure() and ProcessorFormatter(foreign_pre_chain=...).
    """
    return [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="%H:%M:%S"),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
    ]


def _make_console_stream() -> Any:
    """
    Return a writable stream backed by Rich's Console.
    force_terminal=True enables ANSI output on Windows without manual
    ENABLE_VIRTUAL_TERMINAL_PROCESSING calls. Falls back to sys.stdout on
    import failure.
    """
    try:
        from rich.console import Console  # noqa: PLC0415

        return Console(highlight=False, force_terminal=True).file
    except Exception:
        return sys.stdout


def _configure_rich(level: int) -> None:
    """
    Primary path: unified pipeline routing both structlog and stdlib records
    through a single ProcessorFormatter + StreamHandler.

    Flow:
      structlog call → structlog processors → wrap_for_formatter
        ↓
      stdlib LogRecord → ProcessorFormatter
        - foreign (stdlib) records: foreign_pre_chain applied first
        - structlog records: already processed, wrap_for_formatter skips pre_chain
        ↓
      _LineRenderer → StreamHandler (Rich Console stream)
    """
    shared = _shared_processors()

    formatter = structlog.stdlib.ProcessorFormatter(
        processor=_LineRenderer(),
        foreign_pre_chain=shared,
    )

    handler = logging.StreamHandler(_make_console_stream())
    handler.setLevel(level)
    handler.setFormatter(formatter)

    # Clear any handlers already installed (e.g. from a prior basicConfig call)
    # before installing ours to prevent duplicate output.
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)

    for name in _THIRD_PARTY_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)

    # Route structlog through stdlib so records reach our handler above.
    # ProcessorFormatter.wrap_for_formatter must be the final processor.
    structlog.configure(
        processors=[
            *shared,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.make_filtering_bound_logger(level),
        cache_logger_on_first_use=True,
    )


def _configure_fallback(level: int) -> None:
    """
    Safe fallback activated when primary path raises. Preserves field order
    as closely as possible. Never raises.
    """
    try:
        # force=True removes any previously installed handlers before adding
        # the new StreamHandler, preventing duplicate output.
        logging.basicConfig(
            level=level,
            stream=sys.stderr,
            format="%(asctime)s %(levelname)-8s %(name)s %(message)s",
            datefmt="%H:%M:%S",
            force=True,
        )
        for name in _THIRD_PARTY_LOGGERS:
            logging.getLogger(name).setLevel(logging.WARNING)

        structlog.configure(
            processors=[
                structlog.processors.add_log_level,
                structlog.processors.TimeStamper(fmt="%H:%M:%S"),
                structlog.dev.ConsoleRenderer(),
            ],
            wrapper_class=structlog.make_filtering_bound_logger(level),
            logger_factory=structlog.PrintLoggerFactory(),
        )
    except Exception:  # pragma: no cover
        pass  # absolute last resort — let the app start unlogged


def configure_logging() -> None:
    level = getattr(logging, settings.log_level.upper(), logging.INFO)
    try:
        _configure_rich(level)
    except Exception:
        _configure_fallback(level)
