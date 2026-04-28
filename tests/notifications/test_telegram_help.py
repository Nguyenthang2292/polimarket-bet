from __future__ import annotations

from src.notifications.telegram_help import build_command_help_text


def test_command_help_includes_live_manual_provider_commands() -> None:
    text = build_command_help_text()

    assert "*LIVE Headless*" in text
    assert "`/scan_now` - Reset provider circuits and scan immediately" in text
    assert "`/provider_reset [all|grok|gemini]` - Reset provider circuit state" in text
