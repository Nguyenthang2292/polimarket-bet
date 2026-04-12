import pytest


@pytest.fixture(autouse=True)
def mock_settings_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Provide safe test defaults for all required environment variables."""
    monkeypatch.setenv("POLYMARKET_PRIVATE_KEY", "0xdeadbeef")
    monkeypatch.setenv("POLYMARKET_FUNDER_ADDRESS", "0xfunder")
    monkeypatch.setenv("POLYMARKET_API_KEY", "test-api-key")
    monkeypatch.setenv("POLYMARKET_API_SECRET", "test-secret")
    monkeypatch.setenv("POLYMARKET_API_PASSPHRASE", "test-pass")
    monkeypatch.setenv("GROK_API_KEY", "test-grok-key")
    monkeypatch.setenv("GEMINI_TEXT_API_KEY", "test-gemini-key")
    monkeypatch.setenv("AWS_REGION", "ap-southeast-1")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test")
    monkeypatch.setenv("DYNAMODB_TABLE_PREFIX", "test-polymarket-bot")
    monkeypatch.setenv("DRY_RUN", "false")
