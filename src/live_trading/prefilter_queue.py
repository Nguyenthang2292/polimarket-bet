from __future__ import annotations

import importlib
import sys
from typing import TYPE_CHECKING, Any, cast

# Provide a typed name so static analyzers see the symbol on this module.
# At runtime the module is replaced with the real implementation below.
PrefilterPriorityQueue: Any = None

if TYPE_CHECKING:
	# If type-checking, prefer the concrete import for richer type information.
	from src.live_trading.prefilter.prefilter_queue import PrefilterPriorityQueue as _PrefilterPriorityQueue

	PrefilterPriorityQueue = cast(Any, _PrefilterPriorityQueue)

_impl = importlib.import_module("src.live_trading.prefilter.prefilter_queue")
sys.modules[__name__] = _impl

