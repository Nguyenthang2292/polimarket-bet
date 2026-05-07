from __future__ import annotations

import importlib
import sys
from typing import TYPE_CHECKING, Any, cast

# Make static analyzers aware of these names on the shim module.
CountdownPrioritizer: Any = None
combined_score: Any = None

if TYPE_CHECKING:
	# Prefer concrete imports when type-checking for better type info.
	from src.live_trading.prefilter.countdown_prioritizer import (
		CountdownPrioritizer as _CountdownPrioritizer,
		combined_score as _combined_score,
	)

	CountdownPrioritizer = cast(Any, _CountdownPrioritizer)
	combined_score = cast(Any, _combined_score)

_impl = importlib.import_module("src.live_trading.prefilter.countdown_prioritizer")
sys.modules[__name__] = _impl

