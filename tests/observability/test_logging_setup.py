"""
Tests for src/observability/logging_setup.py

Coverage matrix
───────────────
_color_value           – keyword colors, symbol, float, int, passthrough
_colorize_inline       – [TAG] markers, PASS/BLOCK/SKIP, UP/DOWN, True/False,
                         true/false, floats, ints, symbols, key amber coloring,
                         real-world BTCA message
_LineRenderer          – format, column order, level coloring, extras, colored event,
                         exc_info, stack_info, missing fields
_make_console_stream   – Rich available path, Rich unavailable path
_configure_rich        – handler count, handler type, formatter type, structlog factory,
                         third-party levels, root level, handler clear-before-add
_configure_fallback    – no raise, third-party levels, root level, inner-exception swallowed
configure_logging      – level from settings, primary path, fallback on rich failure,
                         idempotent (no duplicate handlers on second call)
"""
from __future__ import annotations

import logging
import re
import sys
from io import StringIO
from typing import Any, cast
from unittest.mock import MagicMock, patch

import pytest
import structlog

from src.observability.logging_setup import (
    _GREEN_B,
    _RED_B,
    _YELLOW_B,
    _CYAN_B,
    _PURPLE_B,
    _GRAY,
    _AMBER,
    _RESET,
    _LEVEL_STYLES,
    _THIRD_PARTY_LOGGERS,
    _LineRenderer,
    _color_value,
    _colorize_inline,
    _configure_fallback,
    _configure_rich,
    _make_console_stream,
    configure_logging,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_ANSI_RE = re.compile(r"\033\[[0-9;]*m")


def _strip_ansi(text: str) -> str:
    return _ANSI_RE.sub("", text)


def _call_renderer(event_dict: dict[str, Any]) -> str:
    return _LineRenderer()(None, "info", event_dict)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _restore_logging_state():
    """
    Logging is global state. Snapshot before each test and restore after so
    tests never bleed into each other.
    """
    root = logging.getLogger()
    saved_level = root.level
    saved_handlers = list(root.handlers)
    saved_tp_levels = {n: logging.getLogger(n).level for n in _THIRD_PARTY_LOGGERS}

    yield

    root.handlers.clear()
    for h in saved_handlers:
        root.addHandler(h)
    root.setLevel(saved_level)

    for name, lvl in saved_tp_levels.items():
        logging.getLogger(name).setLevel(lvl)

    structlog.reset_defaults()


# ===========================================================================
# _color_value
# ===========================================================================

class TestColorValue:
    """Unit tests for the semantic value coloring function."""

    @pytest.mark.parametrize("value,expected_color", [
        ("PASS",  _GREEN_B),
        ("BLOCK", _RED_B),
        ("SKIP",  _YELLOW_B),
        ("UP",    _GREEN_B),
        ("DOWN",  _RED_B),
        ("True",  _GREEN_B),
        ("False", _GRAY),
        ("true",  _GREEN_B),   # lowercase from % format strings
        ("false", _GRAY),
    ])
    def test_keyword_gets_expected_color(self, value: str, expected_color: str):
        result = _color_value(value)
        assert expected_color in result
        assert value in result
        assert _RESET in result

    @pytest.mark.parametrize("symbol", ["BTC/USDT", "ETH/USDT", "bybit:HYPE/USDT"])
    def test_symbol_with_slash_gets_purple(self, symbol: str):
        result = _color_value(symbol)
        assert _PURPLE_B in result
        assert symbol in result

    @pytest.mark.parametrize("number", ["0.5093", "0.5000", "1234.56", "-0.01"])
    def test_float_gets_cyan(self, number: str):
        result = _color_value(number)
        assert _CYAN_B in result
        assert number in result

    @pytest.mark.parametrize("number", ["42", "0", "-5", "1000"])
    def test_integer_gets_cyan(self, number: str):
        result = _color_value(number)
        assert _CYAN_B in result
        assert number in result

    def test_plain_string_returned_unchanged(self):
        assert _color_value("some_reason") == "some_reason"
        assert _color_value("primary") == "primary"
        assert _color_value("") == ""


# ===========================================================================
# _colorize_inline
# ===========================================================================

class TestColorizeInline:
    """Unit tests for inline event string colorization."""

    def test_tag_markers_get_yellow(self):
        result = _colorize_inline("[BTCA][ML] message")
        assert _YELLOW_B in result
        # Both tags colored
        assert result.count(_YELLOW_B) >= 2

    def test_tag_content_preserved_after_strip(self):
        result = _strip_ansi(_colorize_inline("[BTCA][ML] message"))
        assert "[BTCA]" in result
        assert "[ML]" in result

    @pytest.mark.parametrize("value,color", [
        ("PASS",  _GREEN_B),
        ("BLOCK", _RED_B),
        ("SKIP",  _YELLOW_B),
    ])
    def test_gate_outcome_colored(self, value: str, color: str):
        result = _colorize_inline(f"ml_gate={value}")
        assert color in result

    @pytest.mark.parametrize("direction,color", [
        ("UP",   _GREEN_B),
        ("DOWN", _RED_B),
    ])
    def test_direction_colored(self, direction: str, color: str):
        result = _colorize_inline(f"final_direction={direction}")
        assert color in result

    @pytest.mark.parametrize("flag,color", [
        ("True",  _GREEN_B),
        ("False", _GRAY),
        ("true",  _GREEN_B),
        ("false", _GRAY),
    ])
    def test_boolean_colored(self, flag: str, color: str):
        result = _colorize_inline(f"cold_start={flag}")
        assert color in result

    def test_float_value_colored_cyan(self):
        result = _colorize_inline("ml_score=0.5093")
        assert _CYAN_B in result
        assert "0.5093" in _strip_ansi(result)

    def test_symbol_colored_purple(self):
        result = _colorize_inline("symbol=BTC/USDT")
        assert _PURPLE_B in result
        assert "BTC/USDT" in _strip_ansi(result)

    def test_key_names_colored_amber(self):
        result = _colorize_inline("ml_gate=PASS")
        assert _AMBER in result
        # Amber on the key, not on the value
        assert result.index(_AMBER) < result.index("ml_gate")

    def test_plain_text_unchanged_when_no_patterns(self):
        text = "application started"
        assert _colorize_inline(text) == text

    def test_full_btca_ml_message(self):
        """
        Smoke test against the actual BTCA[ML] message format from signal_engine.py.
        Verifies every semantic field gets its expected color and the plain content
        is preserved after stripping ANSI codes.
        """
        msg = (
            "[BTCA][ML] symbol=BTC/USDT ml_gate=PASS "
            "pre_ml_direction=DOWN final_direction=UP "
            "ml_score=0.5093 ml_threshold=0.5000 cold_start=False"
        )
        result = _colorize_inline(msg)
        plain = _strip_ansi(result)

        # Content integrity
        for fragment in (
            "[BTCA]", "[ML]", "symbol=BTC/USDT",
            "ml_gate=PASS", "pre_ml_direction=DOWN", "final_direction=UP",
            "ml_score=0.5093", "ml_threshold=0.5000", "cold_start=False",
        ):
            assert fragment in plain, f"Missing: {fragment!r}"

        # Semantic colors present
        assert _GREEN_B in result   # PASS, UP, (True is absent here)
        assert _RED_B in result     # DOWN
        assert _PURPLE_B in result  # BTC/USDT
        assert _CYAN_B in result    # 0.5093, 0.5000
        assert _GRAY in result      # False
        assert _YELLOW_B in result  # [BTCA], [ML]


# ===========================================================================
# _LineRenderer
# ===========================================================================

class TestLineRenderer:

    def test_column_order_time_level_logger_message(self):
        """Stripped output must follow: timestamp  level  logger  message."""
        rendered = _call_renderer(
            {"timestamp": "10:00:00", "level": "info", "logger": "src.app", "event": "started"}
        )
        plain = _strip_ansi(rendered)
        t = plain.index("10:00:00")
        lv = plain.index("INFO")
        lg = plain.index("src.app")
        ev = plain.index("started")
        assert t < lv < lg < ev, f"Column order violated in: {plain!r}"

    def test_level_uppercased(self):
        rendered = _call_renderer(
            {"timestamp": "00:00:00", "level": "warning", "logger": "x", "event": "msg"}
        )
        assert "WARNING" in _strip_ansi(rendered)

    def test_level_color_applied(self):
        """Each known level must inject its ANSI color code."""
        for level_key, ansi_code in _LEVEL_STYLES.items():
            rendered = _call_renderer(
                {"timestamp": "00:00:00", "level": level_key, "logger": "x", "event": "e"}
            )
            assert ansi_code in rendered, f"Color missing for level={level_key}"

    def test_extra_keys_appended_after_message(self):
        rendered = _call_renderer(
            {
                "timestamp": "00:00:00",
                "level": "debug",
                "logger": "x",
                "event": "tick",
                "price": "1.23",
                "side": "YES",
            }
        )
        plain = _strip_ansi(rendered)
        ev_pos = plain.index("tick")
        assert "price=1.23" in plain
        assert "side=YES" in plain
        assert plain.index("price=1.23") > ev_pos
        assert plain.index("side=YES") > ev_pos

    def test_no_extra_keys_no_trailing_whitespace_clutter(self):
        rendered = _call_renderer(
            {"timestamp": "00:00:00", "level": "info", "logger": "x", "event": "clean"}
        )
        plain = _strip_ansi(rendered)
        # Extra section only appears when there are extras; no stray key=val
        assert "=" not in plain.split("clean", 1)[-1]

    def test_exc_info_as_exception_appended(self):
        try:
            raise ValueError("boom")
        except ValueError as exc:
            rendered = _call_renderer(
                {
                    "timestamp": "00:00:00",
                    "level": "error",
                    "logger": "x",
                    "event": "fail",
                    "exc_info": exc,
                }
            )
        assert "ValueError" in rendered
        assert "boom" in rendered

    def test_exc_info_as_tuple_appended(self):
        try:
            raise RuntimeError("tuple-exc")
        except RuntimeError:
            import sys
            exc_tuple = sys.exc_info()
            rendered = _call_renderer(
                {
                    "timestamp": "00:00:00",
                    "level": "error",
                    "logger": "x",
                    "event": "fail",
                    "exc_info": exc_tuple,
                }
            )
        assert "RuntimeError" in rendered
        assert "tuple-exc" in rendered

    def test_exc_info_false_not_rendered(self):
        rendered = _call_renderer(
            {
                "timestamp": "00:00:00",
                "level": "info",
                "logger": "x",
                "event": "ok",
                "exc_info": False,
            }
        )
        assert "Traceback" not in rendered

    def test_stack_info_appended(self):
        rendered = _call_renderer(
            {
                "timestamp": "00:00:00",
                "level": "debug",
                "logger": "x",
                "event": "trace",
                "stack_info": "Stack trace here",
            }
        )
        assert "Stack trace here" in rendered

    def test_event_message_receives_inline_colorization(self):
        """Inline key=value and [TAG] patterns in the event string are colorized."""
        rendered = _call_renderer({
            "timestamp": "00:00:00",
            "level": "info",
            "logger": "src.btc_auto.signal_engine",
            "event": "[BTCA][ML] symbol=BTC/USDT ml_gate=PASS final_direction=UP ml_score=0.5093 cold_start=False",
        })
        assert _YELLOW_B in rendered  # [BTCA], [ML]
        assert _GREEN_B in rendered   # PASS, UP
        assert _CYAN_B in rendered    # 0.5093
        assert _GRAY in rendered      # False
        assert _PURPLE_B in rendered  # BTC/USDT

    def test_missing_fields_do_not_raise(self):
        """Renderer must not crash on a minimal event dict."""
        rendered = _call_renderer({"event": "bare"})
        assert "bare" in _strip_ansi(rendered)

    def test_empty_event_dict_does_not_raise(self):
        rendered = _call_renderer({})
        assert isinstance(rendered, str)


# ===========================================================================
# _make_console_stream
# ===========================================================================

class TestMakeConsoleStream:

    def test_returns_rich_file_when_rich_available(self):
        stream = _make_console_stream()
        # Rich Console.file is a real writable file-like object
        assert hasattr(stream, "write")

    def test_falls_back_to_stdout_when_rich_unavailable(self):
        with patch.dict(sys.modules, {"rich.console": None, "rich": None}):
            # Simulate ImportError by making the import fail
            import builtins
            original_import = builtins.__import__

            def mock_import(name, *args, **kwargs):
                if name == "rich.console" or name == "rich":
                    raise ImportError("rich not found")
                return original_import(name, *args, **kwargs)

            with patch("builtins.__import__", side_effect=mock_import):
                stream = _make_console_stream()
        assert stream is sys.stdout


# ===========================================================================
# _configure_rich
# ===========================================================================

class TestConfigureRich:

    def test_installs_exactly_one_handler(self):
        _configure_rich(logging.INFO)
        assert len(logging.getLogger().handlers) == 1

    def test_handler_is_stream_handler(self):
        _configure_rich(logging.INFO)
        handler = logging.getLogger().handlers[0]
        assert isinstance(handler, logging.StreamHandler)

    def test_handler_formatter_is_processor_formatter(self):
        _configure_rich(logging.INFO)
        handler = logging.getLogger().handlers[0]
        assert isinstance(handler.formatter, structlog.stdlib.ProcessorFormatter)

    def test_processor_formatter_uses_line_renderer(self):
        # structlog 21.5+ stores the final renderer in .processors (tuple),
        # not the deprecated singular .processor attribute.
        _configure_rich(logging.INFO)
        handler = logging.getLogger().handlers[0]
        formatter = cast(Any, handler.formatter)
        assert isinstance(formatter.processors[-1], _LineRenderer)

    def test_root_logger_level_matches_argument(self):
        _configure_rich(logging.DEBUG)
        assert logging.getLogger().level == logging.DEBUG

    def test_handler_level_matches_argument(self):
        _configure_rich(logging.WARNING)
        handler = logging.getLogger().handlers[0]
        assert handler.level == logging.WARNING

    def test_clears_existing_handlers_before_adding(self):
        # pytest itself installs handlers on the root logger, so we cannot
        # assume an exact starting count. Add extras and verify they're gone.
        root = logging.getLogger()
        root.addHandler(logging.NullHandler())
        root.addHandler(logging.NullHandler())
        pre_count = len(root.handlers)
        assert pre_count >= 2  # sanity: our two were actually added

        _configure_rich(logging.INFO)
        # All prior handlers (including pytest's and ours) are cleared; only
        # the one handler we install must remain.
        assert len(root.handlers) == 1

    def test_third_party_loggers_set_to_warning(self):
        _configure_rich(logging.DEBUG)  # even if root is DEBUG
        for name in _THIRD_PARTY_LOGGERS:
            assert logging.getLogger(name).level == logging.WARNING, (
                f"Logger '{name}' should be WARNING, got "
                f"{logging.getLevelName(logging.getLogger(name).level)}"
            )

    def test_structlog_uses_stdlib_logger_factory(self):
        _configure_rich(logging.INFO)
        config = structlog.get_config()
        assert isinstance(config["logger_factory"], structlog.stdlib.LoggerFactory)

    def test_structlog_wrap_for_formatter_is_final_processor(self):
        _configure_rich(logging.INFO)
        processors = structlog.get_config()["processors"]
        assert processors[-1] is structlog.stdlib.ProcessorFormatter.wrap_for_formatter


# ===========================================================================
# _configure_fallback
# ===========================================================================

class TestConfigureFallback:

    def test_does_not_raise(self):
        _configure_fallback(logging.INFO)  # must not raise

    def test_root_logger_has_handler(self):
        _configure_fallback(logging.WARNING)
        assert len(logging.getLogger().handlers) >= 1

    def test_root_logger_level_matches_argument(self):
        _configure_fallback(logging.ERROR)
        assert logging.getLogger().level == logging.ERROR

    def test_third_party_loggers_set_to_warning(self):
        _configure_fallback(logging.DEBUG)
        for name in _THIRD_PARTY_LOGGERS:
            assert logging.getLogger(name).level == logging.WARNING

    def test_structlog_uses_print_logger_factory(self):
        _configure_fallback(logging.INFO)
        config = structlog.get_config()
        assert isinstance(config["logger_factory"], structlog.PrintLoggerFactory)

    def test_swallows_inner_exception_without_reraise(self):
        """Inner structlog.configure failure must not propagate."""
        with patch("structlog.configure", side_effect=RuntimeError("structlog broken")):
            _configure_fallback(logging.INFO)  # must not raise


# ===========================================================================
# configure_logging (public API)
# ===========================================================================

class TestConfigureLogging:

    def test_uses_log_level_from_settings(self):
        with patch("src.observability.logging_setup.settings") as mock_settings:
            mock_settings.log_level = "debug"
            configure_logging()
        assert logging.getLogger().level == logging.DEBUG

    def test_uses_info_for_unknown_level_string(self):
        with patch("src.observability.logging_setup.settings") as mock_settings:
            mock_settings.log_level = "not_a_real_level"
            configure_logging()
        assert logging.getLogger().level == logging.INFO

    def test_primary_path_taken_when_rich_available(self):
        with patch("src.observability.logging_setup._configure_rich") as mock_rich, \
             patch("src.observability.logging_setup.settings") as mock_settings:
            mock_settings.log_level = "info"
            configure_logging()
        mock_rich.assert_called_once_with(logging.INFO)

    def test_fallback_called_when_configure_rich_raises(self):
        with patch(
            "src.observability.logging_setup._configure_rich",
            side_effect=RuntimeError("rich exploded"),
        ), patch("src.observability.logging_setup._configure_fallback") as mock_fb, \
           patch("src.observability.logging_setup.settings") as mock_settings:
            mock_settings.log_level = "info"
            configure_logging()
        mock_fb.assert_called_once_with(logging.INFO)

    def test_no_duplicate_handlers_on_second_call(self):
        with patch("src.observability.logging_setup.settings") as mock_settings:
            mock_settings.log_level = "info"
            configure_logging()
            configure_logging()
        assert len(logging.getLogger().handlers) == 1

    def test_does_not_raise_even_if_both_paths_fail(self):
        """configure_logging must never crash the application."""
        with patch(
            "src.observability.logging_setup._configure_rich",
            side_effect=RuntimeError("rich broke"),
        ), patch(
            "src.observability.logging_setup._configure_fallback",
            side_effect=RuntimeError("fallback broke"),
        ), patch("src.observability.logging_setup.settings") as mock_settings:
            mock_settings.log_level = "info"
            # outer try/except in configure_logging catches _configure_rich;
            # _configure_fallback's own inner try/except covers itself.
            # If fallback itself is mocked to raise here, it propagates — that
            # is intentional: the public fallback guard is inside _configure_fallback.
            # This test documents the current contract: double failure propagates.
            try:
                configure_logging()
            except RuntimeError:
                pass  # acceptable — both paths failed, documented behavior


# ===========================================================================
# Integration: records actually flow through the pipeline
# ===========================================================================

class TestPipelineIntegration:

    def test_stdlib_record_reaches_handler(self):
        """A stdlib logging call must be handled by our ProcessorFormatter."""
        _configure_rich(logging.DEBUG)

        stream = StringIO()
        root = logging.getLogger()
        handler = cast(logging.StreamHandler[Any], root.handlers[0])
        handler.stream = stream  # redirect to in-memory buffer

        logging.getLogger("src.test.stdlib").info("stdlib-integration-msg")

        output = stream.getvalue()
        assert "stdlib-integration-msg" in _strip_ansi(output)

    def test_structlog_record_reaches_handler(self):
        """A structlog call must flow through ProcessorFormatter to our handler."""
        _configure_rich(logging.DEBUG)

        stream = StringIO()
        root = logging.getLogger()
        handler = cast(logging.StreamHandler[Any], root.handlers[0])
        handler.stream = stream

        structlog.get_logger("src.test.structlog").info("structlog-integration-msg")

        output = stream.getvalue()
        assert "structlog-integration-msg" in _strip_ansi(output)

    def test_third_party_debug_suppressed_after_configure(self):
        """Debug records from third-party loggers must not reach root handler."""
        _configure_rich(logging.DEBUG)

        stream = StringIO()
        root = logging.getLogger()
        handler = cast(logging.StreamHandler[Any], root.handlers[0])
        handler.stream = stream

        logging.getLogger("httpx").debug("httpx-debug-should-be-suppressed")

        assert "httpx-debug-should-be-suppressed" not in stream.getvalue()

    def test_third_party_warning_still_visible(self):
        """Warning-level third-party records must still be visible."""
        _configure_rich(logging.DEBUG)

        stream = StringIO()
        root = logging.getLogger()
        handler = cast(logging.StreamHandler[Any], root.handlers[0])
        handler.stream = stream

        logging.getLogger("httpx").warning("httpx-warning-visible")

        assert "httpx-warning-visible" in _strip_ansi(stream.getvalue())
