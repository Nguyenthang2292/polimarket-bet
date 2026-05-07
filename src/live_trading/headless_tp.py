from __future__ import annotations

import importlib
import sys

_impl = importlib.import_module("src.live_trading.headless_mod.tp")
sys.modules[__name__] = _impl

