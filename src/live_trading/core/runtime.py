from __future__ import annotations

import importlib
import sys

_impl = importlib.import_module("src.live_trading.core.runtime_submodule.main")
sys.modules[__name__] = _impl
