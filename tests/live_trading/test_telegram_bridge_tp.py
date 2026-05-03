from __future__ import annotations

import time
from typing import Any
from unittest.mock import patch

from src.live_trading.telegram_bridge import TelegramBridge


class _DummyNotifier:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def send_async(self, text: str, *, level: str = "info") -> bool:
        self.calls.append((text, level))
        return True


def _bridge() -> tuple[TelegramBridge, _DummyNotifier]:
    notifier = _DummyNotifier()
    return TelegramBridge(notifier=notifier, summary_interval_sec=900.0), notifier


def _tp_payload(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "success": True,
        "market": "Will X happen?",
        "outcome": "YES",
        "fill_price": "0.72",
        "fill_size": "3.0",
        "cost_usdc": "2.0",
        "tier_index": 0,
        "total_tiers": 3,
        "partial_close_pct": 30.0,
        "remaining_qty": "7.0",
        "next_tier_at_pct": 30.0,
    }
    base.update(overrides)
    return base


# ── Bug #10: fill_size guard ──────────────────────────────────────────────────

def test_on_tp_close_does_not_accumulate_pnl_when_fill_size_zero() -> None:
    bridge, notifier = _bridge()

    bridge.safe_on_tp_close(_tp_payload(fill_size="0.0"))

    assert notifier.calls == [], "fill_size=0 should not produce a notification"


def test_on_tp_close_does_not_accumulate_pnl_when_fill_size_negative() -> None:
    bridge, notifier = _bridge()

    bridge.safe_on_tp_close(_tp_payload(fill_size="-1.0"))

    assert notifier.calls == []


def test_on_tp_close_skips_on_failure() -> None:
    bridge, notifier = _bridge()

    bridge.safe_on_tp_close(_tp_payload(success=False))

    assert notifier.calls == []


def test_on_tp_close_sends_notification_for_valid_fill() -> None:
    bridge, notifier = _bridge()

    bridge.safe_on_tp_close(_tp_payload(fill_price="0.72", fill_size="3.0", cost_usdc="2.0"))

    assert notifier.calls, "expected Telegram notification"
    text, level = notifier.calls[-1]
    assert level == "trade"
    assert "PARTIAL TP" in text
    assert "Tier:" in text


def test_on_tp_close_formats_realized_pnl_correctly() -> None:
    bridge, notifier = _bridge()
    # fill_price=0.72, fill_size=3.0 → proceeds=2.16; cost_usdc=2.0 → realized=+0.16
    bridge.safe_on_tp_close(_tp_payload(fill_price="0.72", fill_size="3.0", cost_usdc="2.0"))

    text, _ = notifier.calls[-1]
    assert "+$0.16" in text


def test_on_tp_close_accumulates_session_pnl() -> None:
    bridge, notifier = _bridge()

    bridge.safe_on_tp_close(_tp_payload(fill_price="0.8", fill_size="5.0", cost_usdc="4.0"))
    bridge.safe_on_tp_close(_tp_payload(fill_price="0.9", fill_size="2.0", cost_usdc="1.5"))

    text, _ = notifier.calls[-1]
    # session P&L = (0.8*5 - 4.0) + (0.9*2 - 1.5) = 0.0 + 0.3 = 0.3
    assert "Session P&L" in text


# ── Bug #9: year-safe day tracking ───────────────────────────────────────────

def test_session_pnl_resets_on_new_day() -> None:
    bridge, _ = _bridge()

    # Simulate day 100 of 2025
    with patch("time.gmtime") as mock_gmt:
        mock_gmt.return_value = time.struct_time((2025, 4, 10, 12, 0, 0, 3, 100, 0))
        pnl_day1 = bridge._add_tp_pnl(5.0)
        assert pnl_day1 == 5.0

        pnl_day1_again = bridge._add_tp_pnl(3.0)
        assert pnl_day1_again == 8.0

        # New day (day 101)
        mock_gmt.return_value = time.struct_time((2025, 4, 11, 0, 0, 0, 4, 101, 0))
        pnl_day2 = bridge._add_tp_pnl(2.0)
        assert pnl_day2 == 2.0, "session P&L must reset on new day"


def test_session_pnl_resets_on_new_year_same_day_number() -> None:
    bridge, _ = _bridge()

    with patch("time.gmtime") as mock_gmt:
        # Dec 31 2024 (day 366)
        mock_gmt.return_value = time.struct_time((2024, 12, 31, 23, 0, 0, 1, 366, 0))
        bridge._add_tp_pnl(10.0)

        # Jan 1 2025 (day 1 of new year — would collide with day 1 of 2025 if only using tm_yday)
        mock_gmt.return_value = time.struct_time((2025, 1, 1, 0, 0, 1, 2, 1, 0))
        pnl = bridge._add_tp_pnl(4.0)
        assert pnl == 4.0, "year-boundary: day 1 of 2025 must not collide with day 1 of 2026"


def test_session_pnl_is_not_reset_within_same_day() -> None:
    bridge, _ = _bridge()

    with patch("time.gmtime") as mock_gmt:
        mock_gmt.return_value = time.struct_time((2025, 6, 15, 9, 0, 0, 6, 166, 0))
        bridge._add_tp_pnl(5.0)

        mock_gmt.return_value = time.struct_time((2025, 6, 15, 22, 0, 0, 6, 166, 0))
        pnl = bridge._add_tp_pnl(3.0)
        assert pnl == 8.0


# ── Notification content ──────────────────────────────────────────────────────

def test_tp_close_shows_next_tier_info() -> None:
    bridge, notifier = _bridge()
    bridge.safe_on_tp_close(_tp_payload(next_tier_at_pct=30.0))

    text, _ = notifier.calls[-1]
    assert "Next tier: +30% profit" in text


def test_tp_close_shows_trailing_next_tier() -> None:
    bridge, notifier = _bridge()
    bridge.safe_on_tp_close(_tp_payload(next_tier_at_pct="trailing"))

    text, _ = notifier.calls[-1]
    assert "Next tier: trailing stop" in text


def test_tp_close_shows_remaining_qty() -> None:
    bridge, notifier = _bridge()
    bridge.safe_on_tp_close(_tp_payload(remaining_qty="7.5"))

    text, _ = notifier.calls[-1]
    assert "Remaining" in text
    assert "7.5" in text
