from __future__ import annotations

from datetime import datetime, timezone

from src.btc_auto.wallet_copy.repository import (
    _format_copy_pos,
    _format_time_left,
    _format_wallet_pos,
)


def _utc(dt: str) -> datetime:
    return datetime.fromisoformat(dt).replace(tzinfo=timezone.utc)


NOW = _utc("2026-04-19T12:00:00")


# --- _format_wallet_pos ---

def test_format_wallet_pos_empty() -> None:
    assert _format_wallet_pos([]) == "-"


def test_format_wallet_pos_single() -> None:
    trades = [{"side": "YES", "stake_usdc": 150.0, "opened_at": "2026-04-19T10:00:00"}]
    assert _format_wallet_pos(trades) == "YES $150"


def test_format_wallet_pos_multiple() -> None:
    trades = [
        {"side": "YES", "stake_usdc": 150.0, "opened_at": "2026-04-19T11:00:00"},
        {"side": "NO", "stake_usdc": 80.0, "opened_at": "2026-04-19T10:00:00"},
    ]
    result = _format_wallet_pos(trades)
    assert result == "YES $150 / NO $80"


def test_format_wallet_pos_skips_zero_stake() -> None:
    trades = [{"side": "YES", "stake_usdc": 0.0, "opened_at": "2026-04-19T10:00:00"}]
    assert _format_wallet_pos(trades) == "-"


def test_format_wallet_pos_sorted_newest_first() -> None:
    trades = [
        {"side": "NO", "stake_usdc": 80.0, "opened_at": "2026-04-19T10:00:00"},
        {"side": "YES", "stake_usdc": 150.0, "opened_at": "2026-04-19T11:00:00"},
    ]
    result = _format_wallet_pos(trades)
    assert result.startswith("YES")


# --- _format_copy_pos ---

def test_format_copy_pos_none() -> None:
    text, secs = _format_copy_pos(None, NOW)
    assert text == "-"
    assert secs == 0


def test_format_copy_pos_pending_no_closes_at() -> None:
    item = {"side": "YES", "our_stake_usdc": 45.0, "status": "PENDING"}
    text, secs = _format_copy_pos(item, NOW)
    assert "YES" in text
    assert "$45" in text
    assert "PENDING" in text
    assert secs == 0


def test_format_copy_pos_with_closes_at() -> None:
    item = {
        "side": "YES",
        "our_stake_usdc": 45.0,
        "status": "PENDING",
        "closes_at": "2026-04-19T14:30:00+00:00",
    }
    text, secs = _format_copy_pos(item, NOW)
    assert secs == 9000  # 2h30m = 9000 seconds


def test_format_copy_pos_expired_returns_zero() -> None:
    item = {
        "side": "NO",
        "our_stake_usdc": 20.0,
        "status": "PENDING",
        "closes_at": "2026-04-19T11:00:00+00:00",  # before NOW
    }
    _, secs = _format_copy_pos(item, NOW)
    assert secs == 0


def test_format_copy_pos_with_pnl() -> None:
    item = {"side": "YES", "our_stake_usdc": 45.0, "status": "CLOSED", "pnl_usdc": 12.5}
    text, _ = _format_copy_pos(item, NOW)
    assert "+12.5" in text


def test_format_copy_pos_negative_pnl() -> None:
    item = {"side": "NO", "our_stake_usdc": 30.0, "status": "CLOSED", "pnl_usdc": -30.0}
    text, _ = _format_copy_pos(item, NOW)
    assert "-30.0" in text


# --- _format_time_left ---

def test_format_time_left_zero() -> None:
    assert _format_time_left(0) == "-"


def test_format_time_left_negative() -> None:
    assert _format_time_left(-100) == "-"


def test_format_time_left_minutes_only() -> None:
    assert _format_time_left(45 * 60) == "45m"


def test_format_time_left_hours_and_minutes() -> None:
    assert _format_time_left(2 * 3600 + 34 * 60) == "2h34m"


def test_format_time_left_exact_hour() -> None:
    assert _format_time_left(3600) == "1h00m"


def test_format_time_left_sub_minute() -> None:
    assert _format_time_left(45) == "0m"
