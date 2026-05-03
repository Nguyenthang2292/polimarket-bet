import os
from pathlib import Path
import sys
from types import ModuleType
from unittest.mock import MagicMock

import pytest

# Stub out py_clob_client_v2 (not installed in test env) so that
# src/execution/__init__.py can be imported without the live SDK.
# Register all submodules explicitly so 'from pkg.sub import X' works.
if "py_clob_client_v2" not in sys.modules:
    _clob_submodules = [
        "py_clob_client_v2",
        "py_clob_client_v2.client",
        "py_clob_client_v2.clob_types",
        "py_clob_client_v2.order_builder",
        "py_clob_client_v2.order_builder.constants",
    ]
    for _mod_name in _clob_submodules:
        _m = MagicMock()
        _m.__name__ = _mod_name
        _m.__package__ = _mod_name.rsplit(".", 1)[0] if "." in _mod_name else _mod_name
        _m.__path__ = []
        _m.__spec__ = None
        sys.modules[_mod_name] = _m


PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


@pytest.fixture(autouse=True)
def mock_settings_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Provide safe test defaults for all required environment variables."""
    defaults = {
        "POLYMARKET_PRIVATE_KEY": "0xdeadbeef",
        "POLYMARKET_FUNDER_ADDRESS": "0xfunder",
        "POLYMARKET_API_KEY": "test-api-key",
        "POLYMARKET_API_SECRET": "test-secret",
        "POLYMARKET_API_PASSPHRASE": "test-pass",
        "GROK_API_KEY": "test-grok-key",
        "GEMINI_TEXT_API_KEY": "test-gemini-key",
        "AWS_REGION": "ap-southeast-1",
        "AWS_ACCESS_KEY_ID": "test",
        "AWS_SECRET_ACCESS_KEY": "test",
        "DYNAMODB_TABLE_PREFIX": "test-polymarket-bot",
        "DRY_RUN": "false",
    }
    for key, value in defaults.items():
        if not os.getenv(key):
            monkeypatch.setenv(key, value)
