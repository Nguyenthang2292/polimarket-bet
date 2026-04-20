import os
from pathlib import Path
import sys

import pytest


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
