from __future__ import annotations

import asyncio

import pytest

from src.btc_auto.multi_agent import headless
from src.btc_auto.multi_agent.models import MultiAgentConfig


def test_validate_env_missing_keys_raises_runtime_error(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in headless._REQUIRED_RUNTIME_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)

    with pytest.raises(RuntimeError, match="Missing required env keys"):
        headless._validate_runtime_env()


def test_load_multi_agent_payload_fallback_for_missing_file(tmp_path) -> None:
    payload = headless._load_multi_agent_payload(tmp_path / "missing.yaml")
    assert payload == {}


def test_build_telegram_notifier_optional(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    assert headless._build_telegram_notifier() is None


def test_build_execution_gateway_returns_none_when_disabled() -> None:
    config = MultiAgentConfig.from_mapping({"ensemble": {"execution_enabled": False}})
    assert headless._build_execution_gateway(config) is None


def test_build_execution_gateway_returns_none_when_missing_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for key in headless._REQUIRED_EXECUTION_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    config = MultiAgentConfig.from_mapping({"ensemble": {"execution_enabled": True}})
    assert headless._build_execution_gateway(config) is None


@pytest.mark.asyncio
async def test_stop_signal_path_calls_orchestrator_stop(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    config_path = tmp_path / "control_config.yaml"
    config_path.write_text("multi_agent: {}\n", encoding="utf-8")

    for key in headless._REQUIRED_RUNTIME_ENV_KEYS:
        monkeypatch.setenv(key, "x")
    monkeypatch.setenv("GEMINI_API_KEYS", "k1")
    monkeypatch.setenv("MULTI_AGENT_CONFIG_PATH", str(config_path))
    monkeypatch.setenv("LOG_LEVEL", "INFO")

    class _DummyGemini:
        def __init__(self, *args, **kwargs) -> None:  # noqa: D401, ANN002, ANN003
            _ = (args, kwargs)

    class _DummyKeyPool:
        def __init__(self, keys) -> None:  # noqa: ANN001
            self._keys = tuple(keys)

        def keys(self):  # noqa: ANN201
            return self._keys

    class _DummyNotifier:
        enabled = True

    calls: dict[str, int] = {"start": 0, "stop": 0}

    class _DummyOrchestrator:
        def __init__(self, *args, **kwargs) -> None:  # noqa: ANN002, ANN003
            self._stop_event = kwargs["stop_event"]

        async def start(self) -> None:
            calls["start"] += 1

        async def stop(self) -> None:
            calls["stop"] += 1

    def _install_signal_handlers(stop_event: asyncio.Event) -> None:
        stop_event.set()

    monkeypatch.setattr(headless, "GeminiAgentClient", _DummyGemini)
    monkeypatch.setattr(headless, "KeyPool", _DummyKeyPool)
    monkeypatch.setattr(headless, "_build_telegram_notifier", lambda: _DummyNotifier())
    monkeypatch.setattr(headless, "AgentOrchestrator", _DummyOrchestrator)
    monkeypatch.setattr(headless, "_install_signal_handlers", _install_signal_handlers)

    await headless.main()
    assert calls["start"] == 1
    assert calls["stop"] == 1
