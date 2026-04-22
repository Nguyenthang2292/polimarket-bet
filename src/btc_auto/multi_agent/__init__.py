from __future__ import annotations

import importlib
import sys

_TARGET_PACKAGE = "src.multi_agent"
_target = importlib.import_module(_TARGET_PACKAGE)

for name in getattr(_target, "__all__", ()):
    globals()[name] = getattr(_target, name)

_ALIASES = (
    "agents",
    "agents.arbitrage_agent",
    "agents.copycat_agent",
    "agents.news_agent",
    "agents.reader_agent",
    "agents.sniper_agent",
    "agents.whale_agent",
    "base_agent",
    "capital_tracker",
    "ensemble_voter",
    "execution_gateway",
    "event_bus",
    "gemini_client",
    "headless",
    "health_monitor",
    "models",
    "orchestrator",
    "signal_history_repo",
    "signal_store",
    "telegram_controller",
)

for alias in _ALIASES:
    sys.modules[f"{__name__}.{alias}"] = importlib.import_module(f"{_TARGET_PACKAGE}.{alias}")

__all__ = list(getattr(_target, "__all__", ()))
