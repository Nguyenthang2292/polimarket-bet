from __future__ import annotations

import importlib
import sys

_impl = importlib.import_module("src.live_trading.prefilter.fast_scanner")
sys.modules[__name__] = _impl

