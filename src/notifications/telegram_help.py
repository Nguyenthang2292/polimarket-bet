from __future__ import annotations

from typing import Any


def build_command_help_payload() -> dict[str, Any]:
    return {
        "text": build_command_help_text(),
        "level": "info",
        "parse_mode": "Markdown",
    }


def build_command_help_text() -> str:
    return "\n".join(
        [
            "*Command Help*",
            "",
            "*WCOPY*",
            "",
            "`/pause` - Pause wallet copy",
            "`/resume` - Resume wallet copy",
            "`/mode balanced|aggressive` - Switch runtime mode",
            "`/status` - Wallet copy status",
            "`/kill confirm` - Close open positions and pause",
            "`/restart confirm` - Restart runtime",
            "",
            "*LIVE Headless*",
            "",
            "`/live help` - Live command help",
            "`/live status` - Live runtime status + balance",
            "`/live scan_now` - Reset provider circuits and wake scan",
            "`/live provider_reset [all|grok|gemini]` - Reset provider circuit state",
            "`/live prefilter [on|off]` - Toggle FastScanner pre-filter",
            "`/live take_profit [on|off]` - Toggle take-profit scanner",
            "`/live order_cap [amount]` - Get/set max USDC per order",
            "",
            "*`/agents` - Multi-agent control*",
            "",
            "Control:",
            "`/agents pause <name|all>` - Pause agent",
            "`/agents resume <name|all>` - Resume agent",
            "`/agents kill confirm` - Stop multi-agent runtime",
            "`/agents restart confirm` - Restart multi-agent runtime",
            "`/agents reset capital <name|all> [confirm]` - Reset capital",
            "",
            "Status:",
            "`/agents status` - Agent status",
            "`/agents health` - Agent health",
            "`/agents capital` - Capital usage",
            "",
            "Signals/Performance:",
            "`/agents signals [name] [limit=10]` - Recent signals",
            "`/agents performance [24h|7d|30d]` - Performance window",
            "`/agents evaluate <name>` - Force evaluate one agent",
            "",
            "Config:",
            "`/agents config <name>` - Show agent config",
            "`/agents set <name> <param> <value>` - Update agent param",
            "`/agents filter <name> on|off` - Toggle Gemini filter",
            "",
            "Help:",
            "`/agents help` - Open help menu",
            "`/agents help control` - Control group",
            "`/agents help status` - Status group",
            "`/agents help signals` - Signals group",
            "`/agents help config` - Config group",
            "",
            "*`/ensemble` - Ensemble voting*",
            "",
            "`/ensemble status` - Ensemble status",
            "`/ensemble history [limit=20]` - Decision history",
            "`/ensemble help` - Open ensemble help",
        ]
    )
