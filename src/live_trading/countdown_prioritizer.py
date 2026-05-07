from __future__ import annotations

import importlib
import sys
from typing import TYPE_CHECKING, Any

# Make static analyzers aware of these names on the shim module.
CountdownPrioritizer: Any = None
combined_score: Any = None

if TYPE_CHECKING:
	# Prefer concrete imports when type-checking for better type info.
	from src.live_trading.prefilter.countdown_prioritizer import CountdownPrioritizer, combined_score  # type: ignore

_impl = importlib.import_module("src.live_trading.prefilter.countdown_prioritizer")
sys.modules[__name__] = _impl

