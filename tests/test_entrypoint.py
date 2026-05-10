from __future__ import annotations

import asyncio as py_asyncio
import sys
import types

import pytest

import src.entrypoint as entrypoint


def _patch_asyncio_run(monkeypatch: pytest.MonkeyPatch) -> None:
    def _run(coro):  # noqa: ANN001, ANN202
        loop = py_asyncio.new_event_loop()
        try:
            return loop.run_until_complete(coro)
        finally:
            loop.close()

    monkeypatch.setattr(entrypoint.asyncio, "run", _run)


def _install_headless_modules(monkeypatch: pytest.MonkeyPatch, calls: list[str]) -> None:
    wallet_mod = types.ModuleType("src.wallet_copy.headless")
    multi_mod = types.ModuleType("src.multi_agent.headless")

    async def _wcopy_main() -> None:
        calls.append("wcopy")

    async def _multi_main() -> None:
        calls.append("multi_agent")

    wallet_mod.main = _wcopy_main  # type: ignore[attr-defined]
    multi_mod.main = _multi_main  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "src.wallet_copy.headless", wallet_mod)
    monkeypatch.setitem(sys.modules, "src.multi_agent.headless", multi_mod)


def test_run_mode_wcopy_calls_wallet_copy_main(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    _patch_asyncio_run(monkeypatch)
    _install_headless_modules(monkeypatch, calls)
    monkeypatch.setenv("RUN_MODE", "wcopy")

    entrypoint.main()
    assert calls == ["wcopy"]


def test_run_mode_multi_agent_calls_multi_agent_main(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    _patch_asyncio_run(monkeypatch)
    _install_headless_modules(monkeypatch, calls)
    monkeypatch.setenv("RUN_MODE", "multi_agent")

    entrypoint.main()
    assert calls == ["multi_agent"]


def test_run_mode_all_calls_shared_runner(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    _patch_asyncio_run(monkeypatch)

    async def _run_all_stub() -> None:
        calls.append("all")

    monkeypatch.setattr(entrypoint, "_run_all", _run_all_stub)
    monkeypatch.setenv("RUN_MODE", "all")

    entrypoint.main()
    assert calls == ["all"]


def test_run_mode_invalid_raises_value_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RUN_MODE", "invalid")
    with pytest.raises(ValueError, match="Unknown RUN_MODE"):
        entrypoint.main()


@pytest.mark.asyncio
async def test_run_all_wires_monitor_event_bus_from_orchestrator(monkeypatch: pytest.MonkeyPatch) -> None:
    import src.enrichment.provider_mesh.key_pool as key_pool_module
    import src.multi_agent as multi_agent_module
    import src.multi_agent.gemini_client as gemini_module
    import src.multi_agent.headless as multi_headless
    import src.wallet_copy as wallet_copy_module
    import src.wallet_copy.headless as wallet_headless

    captured: dict[str, object] = {}

    class _FakeMultiAgentConfig:
        def __init__(self) -> None:
            self.gemini = types.SimpleNamespace(
                model="gemini-test",
                fallback_models=["gemini-fallback"],
            )

        @classmethod
        def from_mapping(cls, payload: dict[str, object]) -> "_FakeMultiAgentConfig":
            captured["multi_payload"] = payload
            return cls()

    class _FakeWalletCopyConfig:
        def __init__(self) -> None:
            self.enabled = True

        @classmethod
        def from_mapping(cls, payload: dict[str, object]) -> "_FakeWalletCopyConfig":
            captured["wallet_payload"] = payload
            return cls()

    class _FakeKeyPool:
        def __init__(self, keys: list[str]) -> None:
            captured["gemini_keys"] = list(keys)

    class _FakeGeminiClient:
        def __init__(
            self,
            *,
            key_pool: object,
            model: str,
            fallback_models: object | None = None,
        ) -> None:
            captured["gemini_key_pool"] = key_pool
            captured["gemini_model"] = model
            captured["gemini_fallback_models"] = fallback_models

    class _FakeOrchestrator:
        def __init__(
            self,
            *,
            config: object,
            gemini_client: object,
            telegram_notifier: object | None,
            stop_event: py_asyncio.Event,
            execution_gateway: object | None = None,
            open_positions_provider: object | None = None,
        ) -> None:
            captured["orchestrator_config"] = config
            captured["orchestrator_gemini_client"] = gemini_client
            captured["orchestrator_notifier"] = telegram_notifier
            captured["orchestrator_stop_event"] = stop_event
            captured["orchestrator_execution_gateway"] = execution_gateway
            captured["orchestrator_open_positions_provider"] = open_positions_provider
            self._event_bus = object()
            captured["orchestrator_event_bus"] = self._event_bus
            self._stop_calls = 0

        @property
        def event_bus(self) -> object:
            return self._event_bus

        async def start(self) -> None:
            captured["orchestrator_started"] = True

        async def stop(self) -> None:
            self._stop_calls += 1
            captured["orchestrator_stop_calls"] = self._stop_calls

        def get_status(self) -> dict[str, object]:
            return {"agents": {}, "status": "OK"}

    class _FakeWalletRuntime:
        def __init__(
            self,
            *,
            config: object,
            monitor_event_bus: object | None,
            telegram_notifier: object | None,
            telegram_bot_token: str,
            telegram_authorized_chat_id: int | None,
            telegram_summary_interval_sec: float,
            multi_agent_status_provider: object | None = None,
            external_router: bool = False,
        ) -> None:
            captured["wallet_config"] = config
            captured["monitor_event_bus"] = monitor_event_bus
            captured["wallet_notifier"] = telegram_notifier
            captured["wallet_bot_token"] = telegram_bot_token
            captured["wallet_chat_id"] = telegram_authorized_chat_id
            captured["wallet_summary_interval"] = telegram_summary_interval_sec
            captured["multi_agent_status_provider"] = multi_agent_status_provider
            captured["wallet_external_router"] = external_router
            self._stop_calls = 0

        async def run(self) -> None:
            captured["wallet_run_called"] = True

        async def stop(self) -> None:
            self._stop_calls += 1
            captured["wallet_stop_calls"] = self._stop_calls

        def get_telegram_handlers(self) -> dict[str, object]:
            return {"status": lambda args: "ok"}

    monkeypatch.setattr(multi_headless, "_validate_runtime_env", lambda: None)
    monkeypatch.setattr(wallet_headless, "_validate_runtime_env", lambda: None)
    monkeypatch.setattr(multi_headless, "_load_multi_agent_payload", lambda _path: {"agents": {"copycat": {"enabled": True}}})
    monkeypatch.setattr(wallet_headless, "_load_wallet_copy_payload", lambda _path: {"enabled": True})
    monkeypatch.setattr(multi_headless, "_build_telegram_notifier", lambda: None)
    monkeypatch.setattr(multi_headless, "_build_execution_gateway", lambda _config: "gateway")
    monkeypatch.setattr(wallet_headless, "_build_telegram_notifier", lambda: (None, "", None))
    monkeypatch.setattr(wallet_headless, "_parse_summary_interval_sec", lambda _raw: 3600)
    monkeypatch.setattr(multi_headless, "_install_signal_handlers", lambda stop_event: captured.setdefault("signal_stop_event", stop_event))
    monkeypatch.setattr(multi_agent_module, "MultiAgentConfig", _FakeMultiAgentConfig)
    monkeypatch.setattr(multi_agent_module, "AgentOrchestrator", _FakeOrchestrator)
    monkeypatch.setattr(wallet_copy_module, "WalletCopyConfig", _FakeWalletCopyConfig)
    monkeypatch.setattr(wallet_copy_module, "WalletCopyRuntime", _FakeWalletRuntime)
    monkeypatch.setattr(key_pool_module, "KeyPool", _FakeKeyPool)
    monkeypatch.setattr(key_pool_module, "parse_key_string", lambda raw: [segment for segment in str(raw).split(",") if segment])
    monkeypatch.setattr(gemini_module, "GeminiAgentClient", _FakeGeminiClient)
    monkeypatch.setenv("GEMINI_API_KEYS", "k1,k2")

    await entrypoint._run_all()

    assert captured["wallet_run_called"] is True
    assert captured["orchestrator_started"] is True
    assert captured["monitor_event_bus"] is captured["orchestrator_event_bus"]
    assert captured["orchestrator_execution_gateway"] == "gateway"
    assert captured["gemini_fallback_models"] == ["gemini-fallback"]
    assert captured["signal_stop_event"] is captured["orchestrator_stop_event"]
    assert captured["wallet_external_router"] is True
    assert captured["wallet_stop_calls"] == 1
    assert captured["orchestrator_stop_calls"] == 1


@pytest.mark.asyncio
async def test_run_all_initializes_single_router_for_wallet_and_multi_agent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import src.enrichment.provider_mesh.key_pool as key_pool_module
    import src.multi_agent as multi_agent_module
    import src.multi_agent.gemini_client as gemini_module
    import src.multi_agent.headless as multi_headless
    import src.multi_agent.telegram_controller as telegram_controller_module
    import src.notifications.telegram_router as telegram_router_module
    import src.wallet_copy as wallet_copy_module
    import src.wallet_copy.headless as wallet_headless

    router_started_event = py_asyncio.Event()
    captured: dict[str, object] = {"register_commands_calls": 0}

    class _FakeMultiAgentConfig:
        def __init__(self) -> None:
            self.gemini = types.SimpleNamespace(
                model="gemini-test",
                fallback_models=["gemini-fallback"],
            )

        @classmethod
        def from_mapping(cls, payload: dict[str, object]) -> "_FakeMultiAgentConfig":
            _ = payload
            return cls()

    class _FakeWalletCopyConfig:
        def __init__(self) -> None:
            self.enabled = True

        @classmethod
        def from_mapping(cls, payload: dict[str, object]) -> "_FakeWalletCopyConfig":
            _ = payload
            return cls()

    class _FakeKeyPool:
        def __init__(self, keys: list[str]) -> None:
            _ = keys

    class _FakeGeminiClient:
        def __init__(
            self,
            *,
            key_pool: object,
            model: str,
            fallback_models: object | None = None,
        ) -> None:
            _ = (key_pool, model, fallback_models)

    class _FakeOrchestrator:
        def __init__(
            self,
            *,
            config: object,
            gemini_client: object,
            telegram_notifier: object | None,
            stop_event: py_asyncio.Event,
            execution_gateway: object | None = None,
            open_positions_provider: object | None = None,
        ) -> None:
            _ = (config, gemini_client, telegram_notifier, execution_gateway, open_positions_provider)
            self._event_bus = object()
            self._stop_event = stop_event
            captured["run_all_stop_event"] = stop_event

        @property
        def event_bus(self) -> object:
            return self._event_bus

        async def start(self) -> None:
            captured["orchestrator_start_entered"] = True
            await router_started_event.wait()
            captured["orchestrator_start_completed_after_router"] = True
            return

        async def stop(self) -> None:
            return

        def get_status(self) -> dict[str, object]:
            return {"agents": {}, "status": "OK"}

    class _FakeWalletRuntime:
        def __init__(
            self,
            *,
            config: object,
            monitor_event_bus: object | None,
            telegram_notifier: object | None,
            telegram_bot_token: str,
            telegram_authorized_chat_id: int | None,
            telegram_summary_interval_sec: float,
            multi_agent_status_provider: object | None = None,
            external_router: bool = False,
        ) -> None:
            _ = (
                config,
                monitor_event_bus,
                telegram_notifier,
                telegram_bot_token,
                telegram_authorized_chat_id,
                telegram_summary_interval_sec,
                multi_agent_status_provider,
            )
            captured["wallet_external_router"] = external_router

        async def run(self) -> None:
            stop_event = captured["run_all_stop_event"]
            assert isinstance(stop_event, py_asyncio.Event)
            await stop_event.wait()
            return

        async def stop(self) -> None:
            return

        def get_telegram_handlers(self) -> dict[str, object]:
            return {"status": lambda args: "ok"}

    class _FakeController:
        def __init__(
            self,
            orchestrator: object,
            *,
            config_path: object | None = None,
            live_control_client: object | None = None,
        ) -> None:
            _ = (orchestrator, config_path, live_control_client)

        def get_telegram_handlers(self) -> dict[str, object]:
            return {
                "agents": lambda args: "ok",
                "live": lambda args: "live-ok",
            }

        def get_callback_handlers(self) -> dict[str, object]:
            return {"ma": lambda data, query: None}

    class _FakeRouter:
        def __init__(self, *, bot_token: str, authorized_chat_id: int, notifier: object) -> None:
            captured["router_bot_token"] = bot_token
            captured["router_chat_id"] = authorized_chat_id
            captured["router_notifier"] = notifier

        def register_commands(self, handlers: dict[str, object]) -> None:
            captured["register_commands_calls"] = int(captured["register_commands_calls"]) + 1
            captured[f"commands_{captured['register_commands_calls']}"] = set(handlers)

        def register_callbacks(self, handlers: dict[str, object]) -> None:
            captured["callback_prefixes"] = set(handlers)

        async def run(self, stop_event: py_asyncio.Event) -> None:
            captured["router_run_calls"] = int(captured.get("router_run_calls", 0)) + 1
            router_started_event.set()
            stop_event.set()

    monkeypatch.setattr(multi_headless, "_validate_runtime_env", lambda: None)
    monkeypatch.setattr(wallet_headless, "_validate_runtime_env", lambda: None)
    monkeypatch.setattr(multi_headless, "_load_multi_agent_payload", lambda _path: {"agents": {"copycat": {"enabled": True}}})
    monkeypatch.setattr(wallet_headless, "_load_wallet_copy_payload", lambda _path: {"enabled": True})
    monkeypatch.setattr(multi_headless, "_build_telegram_notifier", lambda: None)
    monkeypatch.setattr(multi_headless, "_build_execution_gateway", lambda _config: "gateway")
    monkeypatch.setattr(
        wallet_headless,
        "_build_telegram_notifier",
        lambda: (object(), "bot-token", 777),
    )
    monkeypatch.setattr(wallet_headless, "_parse_summary_interval_sec", lambda _raw: 3600)
    monkeypatch.setattr(multi_headless, "_install_signal_handlers", lambda stop_event: None)
    monkeypatch.setattr(multi_agent_module, "MultiAgentConfig", _FakeMultiAgentConfig)
    monkeypatch.setattr(multi_agent_module, "AgentOrchestrator", _FakeOrchestrator)
    monkeypatch.setattr(wallet_copy_module, "WalletCopyConfig", _FakeWalletCopyConfig)
    monkeypatch.setattr(wallet_copy_module, "WalletCopyRuntime", _FakeWalletRuntime)
    monkeypatch.setattr(key_pool_module, "KeyPool", _FakeKeyPool)
    monkeypatch.setattr(key_pool_module, "parse_key_string", lambda raw: [segment for segment in str(raw).split(",") if segment])
    monkeypatch.setattr(gemini_module, "GeminiAgentClient", _FakeGeminiClient)
    monkeypatch.setattr(telegram_controller_module, "MultiAgentTelegramController", _FakeController)
    monkeypatch.setattr(telegram_router_module, "TelegramCommandRouter", _FakeRouter)
    monkeypatch.setenv("GEMINI_API_KEYS", "k1,k2")

    await py_asyncio.wait_for(entrypoint._run_all(), timeout=2.0)

    assert captured["wallet_external_router"] is True
    assert captured["router_run_calls"] == 1
    assert captured["orchestrator_start_entered"] is True
    assert captured["orchestrator_start_completed_after_router"] is True
    assert captured["register_commands_calls"] == 2
    assert "live" in captured["commands_2"]
    assert captured["callback_prefixes"] == {"ma"}


@pytest.mark.asyncio
async def test_run_all_registers_telegram_chat_commands_when_notifier_supports_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import src.enrichment.provider_mesh.key_pool as key_pool_module
    import src.multi_agent as multi_agent_module
    import src.multi_agent.gemini_client as gemini_module
    import src.multi_agent.headless as multi_headless
    import src.multi_agent.telegram_controller as telegram_controller_module
    import src.notifications.telegram_router as telegram_router_module
    import src.wallet_copy as wallet_copy_module
    import src.wallet_copy.headless as wallet_headless

    captured: dict[str, object] = {}

    class _FakeNotifier:
        def set_my_commands(
            self,
            commands: list[dict[str, str]],
            *,
            scope_chat_id: int | None = None,
        ) -> bool:
            captured["commands"] = list(commands)
            captured["scope_chat_id"] = scope_chat_id
            return True

    class _FakeMultiAgentConfig:
        def __init__(self) -> None:
            self.gemini = types.SimpleNamespace(
                model="gemini-test",
                fallback_models=["gemini-fallback"],
            )

        @classmethod
        def from_mapping(cls, payload: dict[str, object]) -> "_FakeMultiAgentConfig":
            _ = payload
            return cls()

    class _FakeWalletCopyConfig:
        def __init__(self) -> None:
            self.enabled = True

        @classmethod
        def from_mapping(cls, payload: dict[str, object]) -> "_FakeWalletCopyConfig":
            _ = payload
            return cls()

    class _FakeKeyPool:
        def __init__(self, keys: list[str]) -> None:
            _ = keys

    class _FakeGeminiClient:
        def __init__(
            self,
            *,
            key_pool: object,
            model: str,
            fallback_models: object | None = None,
        ) -> None:
            _ = (key_pool, model, fallback_models)

    class _FakeOrchestrator:
        def __init__(
            self,
            *,
            config: object,
            gemini_client: object,
            telegram_notifier: object | None,
            stop_event: py_asyncio.Event,
            execution_gateway: object | None = None,
            open_positions_provider: object | None = None,
        ) -> None:
            _ = (config, gemini_client, telegram_notifier, execution_gateway, open_positions_provider)
            self._event_bus = object()
            self._stop_event = stop_event

        @property
        def event_bus(self) -> object:
            return self._event_bus

        async def start(self) -> None:
            self._stop_event.set()

        async def stop(self) -> None:
            return

        def get_status(self) -> dict[str, object]:
            return {"agents": {}, "status": "OK"}

    class _FakeWalletRuntime:
        def __init__(
            self,
            *,
            config: object,
            monitor_event_bus: object | None,
            telegram_notifier: object | None,
            telegram_bot_token: str,
            telegram_authorized_chat_id: int | None,
            telegram_summary_interval_sec: float,
            multi_agent_status_provider: object | None = None,
            external_router: bool = False,
        ) -> None:
            _ = (
                config,
                monitor_event_bus,
                telegram_notifier,
                telegram_bot_token,
                telegram_authorized_chat_id,
                telegram_summary_interval_sec,
                multi_agent_status_provider,
                external_router,
            )

        async def run(self) -> None:
            return

        async def stop(self) -> None:
            return

        def get_telegram_handlers(self) -> dict[str, object]:
            return {"status": lambda args: "ok"}

    class _FakeController:
        def __init__(
            self,
            orchestrator: object,
            *,
            config_path: object | None = None,
            live_control_client: object | None = None,
        ) -> None:
            _ = (orchestrator, config_path, live_control_client)

        def get_telegram_handlers(self) -> dict[str, object]:
            return {
                "agents": lambda args: "ok",
                "live": lambda args: "live-ok",
            }

        def get_callback_handlers(self) -> dict[str, object]:
            return {"ma": lambda data, query: None}

    class _FakeRouter:
        def __init__(self, *, bot_token: str, authorized_chat_id: int, notifier: object) -> None:
            _ = (bot_token, authorized_chat_id, notifier)

        def register_commands(self, handlers: dict[str, object]) -> None:
            _ = handlers

        def register_callbacks(self, handlers: dict[str, object]) -> None:
            _ = handlers

        async def run(self, stop_event: py_asyncio.Event) -> None:
            stop_event.set()

    monkeypatch.setattr(multi_headless, "_validate_runtime_env", lambda: None)
    monkeypatch.setattr(wallet_headless, "_validate_runtime_env", lambda: None)
    monkeypatch.setattr(multi_headless, "_load_multi_agent_payload", lambda _path: {"agents": {"copycat": {"enabled": True}}})
    monkeypatch.setattr(wallet_headless, "_load_wallet_copy_payload", lambda _path: {"enabled": True})
    monkeypatch.setattr(multi_headless, "_build_telegram_notifier", lambda: None)
    monkeypatch.setattr(multi_headless, "_build_execution_gateway", lambda _config: "gateway")
    monkeypatch.setattr(
        wallet_headless,
        "_build_telegram_notifier",
        lambda: (_FakeNotifier(), "bot-token", 1950162091),
    )
    monkeypatch.setattr(wallet_headless, "_parse_summary_interval_sec", lambda _raw: 3600)
    monkeypatch.setattr(multi_headless, "_install_signal_handlers", lambda stop_event: None)
    monkeypatch.setattr(multi_agent_module, "MultiAgentConfig", _FakeMultiAgentConfig)
    monkeypatch.setattr(multi_agent_module, "AgentOrchestrator", _FakeOrchestrator)
    monkeypatch.setattr(wallet_copy_module, "WalletCopyConfig", _FakeWalletCopyConfig)
    monkeypatch.setattr(wallet_copy_module, "WalletCopyRuntime", _FakeWalletRuntime)
    monkeypatch.setattr(key_pool_module, "KeyPool", _FakeKeyPool)
    monkeypatch.setattr(
        key_pool_module,
        "parse_key_string",
        lambda raw: [segment for segment in str(raw).split(",") if segment],
    )
    monkeypatch.setattr(gemini_module, "GeminiAgentClient", _FakeGeminiClient)
    monkeypatch.setattr(telegram_controller_module, "MultiAgentTelegramController", _FakeController)
    monkeypatch.setattr(telegram_router_module, "TelegramCommandRouter", _FakeRouter)
    monkeypatch.setenv("GEMINI_API_KEYS", "k1,k2")

    await entrypoint._run_all()

    commands = captured["commands"]
    assert isinstance(commands, list)
    assert any(item["command"] == "help" for item in commands)
    assert any(item["command"] == "live" for item in commands)
    assert any(item["command"] == "agents" for item in commands)
    assert any(item["command"] == "ensemble" for item in commands)
    assert captured["scope_chat_id"] == 1950162091
