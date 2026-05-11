from __future__ import annotations

import asyncio
import sys
import types
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.config import settings
from src.live_trading.headless import (
    _HeadlessSportsOnlyMarketClient,
    _REQUIRED_KEYS,
    _build_enrichment_service,
    _build_live_command_handlers,
    _drain_bus_loop,
    _resolve_polymarket_l2_auth_address,
    _resolve_fast_scan_enabled,
    _resolve_gemini_key_string,
    _resolve_take_profit_runtime_config,
    _run_fast_scan_controller,
    _telegram_command_listener_enabled,
    _validate_env,
)


@pytest.fixture(autouse=True)
def _default_live_headless_mode(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    control_config_path = tmp_path / "control_config.yaml"
    control_config_path.write_text("{}\n", encoding="utf-8")
    monkeypatch.setenv("CONTROL_CONFIG_PATH", str(control_config_path))
    monkeypatch.setattr(settings, "paper_mode", False)


def _fake_settings() -> SimpleNamespace:
    return SimpleNamespace(
        gemini_text_model="gemini-test",
        deepseek_text_model="auto",
        deepseek_base_url="https://api.deepseek.com",
        deepseek_flash_model="deepseek-v4-flash",
        deepseek_pro_model="deepseek-v4-pro",
        deepseek_timeout=70.0,
        grok_api_key="grok-api-key",
        grok_base_url="https://api.x.ai",
        grok_timeout=15.0,
        grok_max_retries=3,
        serpapi_api_key="serp-key",
        serpapi_max_results=10,
        serpapi_timeout=10.0,
        google_trends_alpha_api_key="trends-key",
        google_trends_alpha_bearer_token="trends-token",
        provider_circuit_enabled=False,
        grok_search_max_results=20,
        serpapi_min_results_for_primary=3,
        serpapi_min_relevance_for_primary=0.12,
        signal_cache_ttl_sec=300.0,
        enrichment_backoff_ttl_sec=120.0,
    )


def test_headless_sports_only_market_client_includes_esports() -> None:
    class SourceClient:
        async def fetch_sports_markets(self) -> list[SimpleNamespace]:
            return [
                SimpleNamespace(market_id="nba-1", sport="nba"),
                SimpleNamespace(market_id="nfl-1", sport="nfl"),
                SimpleNamespace(market_id="cs2-1", sport="cs2"),
                SimpleNamespace(market_id="lol-1", sport="league of legends"),
                SimpleNamespace(market_id="esports-1", sport="esports"),
            ]

    async def _run() -> list[SimpleNamespace]:
        return await _HeadlessSportsOnlyMarketClient(SourceClient()).fetch_sports_markets()

    markets = asyncio.run(_run())

    assert [market.market_id for market in markets] == ["nba-1", "nfl-1", "cs2-1", "lol-1", "esports-1"]


def _factory_patch_context(settings: SimpleNamespace | None = None) -> tuple[ExitStack, SimpleNamespace]:
    stack = ExitStack()
    fake_config = types.ModuleType("src.config")
    fake_config.settings = settings or _fake_settings()
    stack.enter_context(patch.dict(sys.modules, {"src.config": fake_config}, clear=False))

    mocks = SimpleNamespace(
        service=object(),
        grok_api=object(),
        gemini_api=object(),
        rotating_gemini_api=object(),
        deepseek_api=object(),
        rotating_deepseek_api=object(),
        fallback_api=object(),
        grok_session=object(),
        gemini_session=object(),
        grok_web=object(),
        gemini_web=object(),
        serp_client=object(),
        pytrends_adapter=object(),
        data_gatherer=object(),
        signal_extractor=object(),
        dual_extractor=object(),
    )
    mocks.GrokClient = stack.enter_context(
        patch("src.enrichment.grok_client.GrokClient", return_value=mocks.grok_api)
    )
    mocks.GeminiTextClient = stack.enter_context(
        patch("src.enrichment.gemini_text_client.GeminiTextClient", return_value=mocks.gemini_api)
    )
    mocks.RotatingFromKeys = stack.enter_context(
        patch(
            "src.enrichment.rotating_gemini_client.RotatingGeminiClient.from_key_string",
            return_value=mocks.rotating_gemini_api,
        )
    )
    mocks.DeepSeekTextClient = stack.enter_context(
        patch("src.enrichment.deepseek_text_client.DeepSeekTextClient", return_value=mocks.deepseek_api)
    )
    mocks.RotatingDeepSeekFromKeys = stack.enter_context(
        patch(
            "src.enrichment.rotating_deepseek_client.RotatingDeepSeekClient.from_key_string",
            return_value=mocks.rotating_deepseek_api,
        )
    )
    mocks.FallbackLLMClient = stack.enter_context(
        patch("src.enrichment.fallback_llm_client.FallbackLLMClient", return_value=mocks.fallback_api)
    )
    mocks.WebSessionManager = stack.enter_context(
        patch(
            "src.enrichment.web_session_manager.WebSessionManager",
            side_effect=[mocks.grok_session, mocks.gemini_session],
        )
    )
    mocks.GrokWebClient = stack.enter_context(
        patch("src.enrichment.grok_web_client.GrokWebClient", return_value=mocks.grok_web)
    )
    mocks.GeminiWebClient = stack.enter_context(
        patch("src.enrichment.gemini_web_client.GeminiWebClient", return_value=mocks.gemini_web)
    )
    mocks.SerpApiClient = stack.enter_context(
        patch("src.enrichment.serp_client.SerpApiClient", return_value=mocks.serp_client)
    )
    mocks.PyTrendsAdapter = stack.enter_context(
        patch("src.enrichment.pytrends_adapter.PyTrendsAdapter", return_value=mocks.pytrends_adapter)
    )
    mocks.DataGatherer = stack.enter_context(
        patch("src.enrichment.data_gatherer.DataGatherer", return_value=mocks.data_gatherer)
    )
    mocks.SignalExtractor = stack.enter_context(
        patch("src.enrichment.signal_extractor.SignalExtractor", return_value=mocks.signal_extractor)
    )
    mocks.DualSignalExtractor = stack.enter_context(
        patch(
            "src.enrichment.dual_signal_extractor.DualSignalExtractor",
            return_value=mocks.dual_extractor,
        )
    )
    mocks.EnrichmentService = stack.enter_context(
        patch("src.enrichment.enrichment_service.EnrichmentService", return_value=mocks.service)
    )
    return stack, mocks


def test_resolve_gemini_key_string_prefers_gemini_api_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEYS", "k1,k2")
    monkeypatch.setenv("GEMINI_TEXT_API_KEYS", "legacy")
    monkeypatch.setenv("GEMINI_TEXT_API_KEY", "single")

    assert _resolve_gemini_key_string() == "k1,k2"


def test_validate_env_accepts_legacy_gemini_text_api_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in _REQUIRED_KEYS:
        monkeypatch.setenv(key, "dummy")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "deepseek")
    monkeypatch.setenv("GEMINI_TEXT_API_KEYS", "k1,k2")

    _validate_env()


def test_resolve_take_profit_runtime_config_prefers_control_store(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "tp_pos_enabled", False)
    monkeypatch.setattr(settings, "tp_pos_target_pct", 10.0)
    monkeypatch.setattr(settings, "tp_pos_slippage_pct", 2.0)
    monkeypatch.setattr(settings, "tp_pos_scan_interval_sec", 5)
    monkeypatch.setattr(settings, "tp_pos_retry_max", 3)
    monkeypatch.setattr(settings, "tp_pos_retry_backoff_sec", 1.0)
    monkeypatch.setattr(settings, "tp_pos_fast_scan_interval_ms", 250)
    monkeypatch.setattr(settings, "tp_pos_degraded_alert_sec", 60.0)
    monkeypatch.setattr(settings, "tp_pos_allow_stale_quote_close", True)

    payload = {
        "tp_pos_enabled": True,
        "tp_pos_target_pct": 88.0,
        "tp_pos_slippage_pct": 1.5,
        "tp_pos_scan_interval_sec": 9,
        "tp_pos_retry_max": 4,
        "tp_pos_retry_backoff_sec": 2.5,
        "tp_pos_fast_scan_interval_ms": 300,
        "tp_pos_degraded_alert_sec": 120.0,
        "tp_pos_allow_stale_quote_close": False,
    }

    with patch("src.live_trading.headless_config._load_control_config_payload", return_value=payload):
        config = _resolve_take_profit_runtime_config()

    assert config["enabled"] is True
    assert config["target_pct"] == 88.0
    assert config["slippage_pct"] == 1.5
    assert config["scan_interval_sec"] == 9
    assert config["retry_max"] == 4
    assert config["retry_backoff_sec"] == 2.5
    assert config["fast_scan_interval_ms"] == 300
    assert config["degraded_alert_sec"] == 120.0
    assert config["allow_stale_quote_close"] is False
    assert settings.tp_pos_enabled is True
    assert settings.tp_pos_target_pct == 88.0


def test_resolve_take_profit_runtime_config_defaults_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "tp_pos_enabled", False)
    monkeypatch.setattr(
        "src.live_trading.headless_config._load_control_config_payload",
        lambda: {},
    )

    config = _resolve_take_profit_runtime_config()

    assert config["enabled"] is False
    assert settings.tp_pos_enabled is False


def test_resolve_fast_scan_enabled_prefers_control_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "src.live_trading.headless_config._load_control_config_payload",
        lambda: {"fast_scan_enabled": False},
    )
    enabled, from_control = _resolve_fast_scan_enabled(True)
    assert enabled is False
    assert from_control is True


def test_resolve_polymarket_l2_auth_address_prefers_signer(monkeypatch: pytest.MonkeyPatch) -> None:
    mock_account = types.SimpleNamespace(from_key=MagicMock(return_value=types.SimpleNamespace(address="0xSigner")))
    monkeypatch.setitem(sys.modules, "eth_account", types.SimpleNamespace(Account=mock_account))

    resolved = _resolve_polymarket_l2_auth_address(
        private_key="0xabc",
        configured_funder_address="0xFunder",
    )

    assert resolved == "0xSigner"
    mock_account.from_key.assert_called_once_with("0xabc")


def test_resolve_polymarket_l2_auth_address_falls_back_when_signer_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mock_account = types.SimpleNamespace(from_key=MagicMock(side_effect=ValueError("bad key")))
    monkeypatch.setitem(sys.modules, "eth_account", types.SimpleNamespace(Account=mock_account))

    resolved = _resolve_polymarket_l2_auth_address(
        private_key="invalid",
        configured_funder_address="0xFunder",
    )

    assert resolved == "0xFunder"


def test_run_fast_scan_controller_toggles_scanner(monkeypatch: pytest.MonkeyPatch) -> None:
    class _DummyFastScanner:
        def __init__(self) -> None:
            self.run_calls = 0
            self.cancel_calls = 0

        async def run(self, stop_event: asyncio.Event) -> None:
            self.run_calls += 1
            try:
                await stop_event.wait()
            except asyncio.CancelledError:
                self.cancel_calls += 1
                raise

    states = [(True, True), (False, True)]
    index = {"value": 0}

    def _resolve(_default: bool) -> tuple[bool, bool]:
        pos = index["value"]
        index["value"] += 1
        if pos < len(states):
            return states[pos]
        return states[-1]

    monkeypatch.setattr("src.live_trading.headless_runtime_helpers._resolve_fast_scan_enabled", _resolve)

    async def _run() -> _DummyFastScanner:
        scanner = _DummyFastScanner()
        stop_event = asyncio.Event()
        task = asyncio.create_task(
            _run_fast_scan_controller(
                stop_event=stop_event,
                fast_scanner=scanner,
                default_enabled=True,
                poll_sec=0.01,
            )
        )
        await asyncio.sleep(0.08)
        stop_event.set()
        await task
        return scanner

    scanner = asyncio.run(_run())
    assert scanner.run_calls == 1
    assert scanner.cancel_calls == 1


def test_telegram_command_listener_enabled_defaults_true(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TELEGRAM_COMMAND_LISTENER_ENABLED", raising=False)
    monkeypatch.delenv("TELEGRAM_COMMAND_ROUTER_ENABLED", raising=False)
    assert _telegram_command_listener_enabled() is True


def test_telegram_command_listener_enabled_explicit_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TELEGRAM_COMMAND_LISTENER_ENABLED", "false")
    monkeypatch.setenv("TELEGRAM_COMMAND_ROUTER_ENABLED", "false")
    assert _telegram_command_listener_enabled() is False


def test_telegram_command_listener_enabled_disables_when_router_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TELEGRAM_COMMAND_LISTENER_ENABLED", raising=False)
    monkeypatch.setenv("TELEGRAM_COMMAND_ROUTER_ENABLED", "true")
    assert _telegram_command_listener_enabled() is False


def test_validate_env_rejects_paper_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in _REQUIRED_KEYS:
        monkeypatch.setenv(key, "dummy")
    monkeypatch.setenv("GEMINI_TEXT_API_KEY", "single")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "deepseek")
    monkeypatch.setattr(settings, "paper_mode", True)

    with pytest.raises(RuntimeError, match="PAPER_MODE must be false"):
        _validate_env()


def test_validate_env_rejects_browser_mode_api_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in _REQUIRED_KEYS:
        monkeypatch.setenv(key, "dummy")
    monkeypatch.setenv("USE_HEADLESS_GROK", "true")
    monkeypatch.setenv("USE_HEADLESS_GEMINI", "true")
    monkeypatch.setenv("GROK_API_FALLBACK_ENABLED", "true")
    monkeypatch.setenv("GEMINI_API_FALLBACK_ENABLED", "false")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "deepseek")

    with pytest.raises(RuntimeError, match="GROK_API_FALLBACK_ENABLED is disabled"):
        _validate_env()

    monkeypatch.setenv("GROK_API_FALLBACK_ENABLED", "false")
    monkeypatch.setenv("GEMINI_API_FALLBACK_ENABLED", "true")

    with pytest.raises(RuntimeError, match="GEMINI_API_FALLBACK_ENABLED is disabled"):
        _validate_env()


def test_validate_env_raises_when_missing_polymarket_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in _REQUIRED_KEYS:
        monkeypatch.setenv(key, "dummy")
    monkeypatch.delenv("POLYMARKET_API_SECRET", raising=False)
    monkeypatch.setenv("GEMINI_TEXT_API_KEY", "single")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "deepseek")

    with pytest.raises(RuntimeError, match="POLYMARKET_API_SECRET"):
        _validate_env()


def test_build_enrichment_service_api_only_uses_api_clients(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("USE_HEADLESS_GROK", "false")
    monkeypatch.setenv("USE_HEADLESS_GEMINI", "false")
    monkeypatch.setenv("GROK_API_FALLBACK_ENABLED", "false")
    monkeypatch.setenv("GEMINI_API_FALLBACK_ENABLED", "false")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "deepseek")
    monkeypatch.delenv("GEMINI_API_KEYS", raising=False)
    monkeypatch.delenv("GEMINI_TEXT_API_KEYS", raising=False)
    monkeypatch.setenv("GEMINI_TEXT_API_KEY", "single")

    stack, mocks = _factory_patch_context()
    with stack:
        service = _build_enrichment_service()

    assert service is mocks.service
    mocks.GrokClient.assert_called_once()
    mocks.DeepSeekTextClient.assert_called_once_with(
        api_key="deepseek",
        model="auto",
        base_url="https://api.deepseek.com",
        flash_model="deepseek-v4-flash",
        pro_model="deepseek-v4-pro",
        timeout=70.0,
    )
    mocks.GeminiTextClient.assert_called_once_with(api_key="single", model="gemini-test")
    mocks.FallbackLLMClient.assert_called_once_with(
        mocks.deepseek_api,
        mocks.gemini_api,
        primary_name="deepseek",
        fallback_name="gemini",
    )
    mocks.RotatingFromKeys.assert_not_called()
    mocks.RotatingDeepSeekFromKeys.assert_not_called()
    mocks.WebSessionManager.assert_not_called()
    mocks.GrokWebClient.assert_not_called()
    mocks.GeminiWebClient.assert_not_called()
    assert mocks.DataGatherer.call_args.kwargs["grok_client"] is mocks.grok_api
    assert mocks.DataGatherer.call_args.kwargs["gemini_client"] is mocks.fallback_api
    assert mocks.SignalExtractor.call_args.kwargs["gemini_client"] is mocks.fallback_api
    assert mocks.DualSignalExtractor.call_args.kwargs["grok_client"] is mocks.grok_api


def test_build_enrichment_service_browser_mode_without_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("USE_HEADLESS_GROK", "true")
    monkeypatch.setenv("USE_HEADLESS_GEMINI", "true")
    monkeypatch.setenv("GROK_API_FALLBACK_ENABLED", "false")
    monkeypatch.setenv("GEMINI_API_FALLBACK_ENABLED", "false")
    monkeypatch.setenv("CONV_CLEANUP_EVERY_N", "7")
    monkeypatch.setenv("CONV_KEEP_LAST_N", "4")
    monkeypatch.setenv("WEB_CLIENT_TIMEOUT_SEC", "55")
    monkeypatch.delenv("WEB_CLIENT_HEADLESS", raising=False)
    monkeypatch.delenv("GROK_PROFILE_DIR", raising=False)
    monkeypatch.delenv("GEMINI_PROFILE_DIR", raising=False)

    stack, mocks = _factory_patch_context()
    with stack:
        _build_enrichment_service()

    mocks.GrokClient.assert_not_called()
    mocks.GeminiTextClient.assert_not_called()
    mocks.RotatingFromKeys.assert_not_called()
    mocks.DeepSeekTextClient.assert_not_called()
    mocks.RotatingDeepSeekFromKeys.assert_not_called()
    assert mocks.WebSessionManager.call_count == 2
    grok_session_kwargs = mocks.WebSessionManager.call_args_list[0].kwargs
    gemini_session_kwargs = mocks.WebSessionManager.call_args_list[1].kwargs
    assert grok_session_kwargs["provider"] == "grok"
    assert grok_session_kwargs["headless"] is False
    assert grok_session_kwargs["profile_dir"] == Path("browser-profiles") / "grok"
    assert grok_session_kwargs["conv_cleanup_every_n"] == 7
    assert grok_session_kwargs["conv_keep_last_n"] == 4
    assert gemini_session_kwargs["provider"] == "gemini"
    assert gemini_session_kwargs["headless"] is False
    assert gemini_session_kwargs["profile_dir"] == Path("browser-profiles") / "gemini"
    assert gemini_session_kwargs["conv_cleanup_every_n"] == 7
    assert gemini_session_kwargs["conv_keep_last_n"] == 4
    mocks.GrokWebClient.assert_called_once_with(
        session_manager=mocks.grok_session,
        fallback_client=None,
        response_timeout_sec=55.0,
    )
    mocks.GeminiWebClient.assert_called_once_with(
        session_manager=mocks.gemini_session,
        fallback_client=None,
        response_timeout_sec=55.0,
    )
    assert mocks.DataGatherer.call_args.kwargs["grok_client"] is mocks.grok_web
    assert mocks.DataGatherer.call_args.kwargs["gemini_client"] is mocks.gemini_web
    assert mocks.DataGatherer.call_args.kwargs["gemini_search_timeout_sec"] == 210.0
    assert mocks.DataGatherer.call_args.kwargs["grok_fallback_fail_fast"] is True
    assert mocks.DataGatherer.call_args.kwargs["gemini_search_fail_fast"] is True
    assert mocks.SignalExtractor.call_args.kwargs["gemini_client"] is mocks.gemini_web
    assert mocks.DualSignalExtractor.call_args.kwargs["grok_client"] is mocks.grok_web
    assert mocks.DualSignalExtractor.call_args.kwargs["grok_extract_timeout_sec"] == 180.0


def test_build_enrichment_service_browser_mode_respects_grok_extract_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("USE_HEADLESS_GROK", "true")
    monkeypatch.setenv("USE_HEADLESS_GEMINI", "true")
    monkeypatch.setenv("GROK_API_FALLBACK_ENABLED", "false")
    monkeypatch.setenv("GEMINI_API_FALLBACK_ENABLED", "false")
    monkeypatch.setenv("GROK_EXTRACT_TIMEOUT_SEC", "240")

    stack, mocks = _factory_patch_context()
    with stack:
        _build_enrichment_service()

    assert mocks.DualSignalExtractor.call_args.kwargs["grok_extract_timeout_sec"] == 240.0


def test_build_enrichment_service_browser_mode_respects_gemini_search_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("USE_HEADLESS_GROK", "true")
    monkeypatch.setenv("USE_HEADLESS_GEMINI", "true")
    monkeypatch.setenv("GROK_API_FALLBACK_ENABLED", "false")
    monkeypatch.setenv("GEMINI_API_FALLBACK_ENABLED", "false")
    monkeypatch.setenv("GEMINI_SEARCH_TIMEOUT_SEC", "240")

    stack, mocks = _factory_patch_context()
    with stack:
        _build_enrichment_service()

    assert mocks.DataGatherer.call_args.kwargs["gemini_search_timeout_sec"] == 240.0


def test_build_enrichment_service_browser_mode_ignores_api_fallbacks(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("USE_HEADLESS_GROK", "true")
    monkeypatch.setenv("USE_HEADLESS_GEMINI", "true")
    monkeypatch.setenv("GROK_API_FALLBACK_ENABLED", "true")
    monkeypatch.setenv("GEMINI_API_FALLBACK_ENABLED", "true")
    monkeypatch.setenv("GEMINI_API_KEYS", "k1,k2")

    stack, mocks = _factory_patch_context()
    with stack:
        _build_enrichment_service()

    mocks.GrokClient.assert_not_called()
    mocks.GeminiTextClient.assert_not_called()
    mocks.RotatingFromKeys.assert_not_called()
    mocks.DeepSeekTextClient.assert_not_called()
    mocks.RotatingDeepSeekFromKeys.assert_not_called()
    mocks.GrokWebClient.assert_called_once_with(
        session_manager=mocks.grok_session,
        fallback_client=None,
        response_timeout_sec=90.0,
    )
    mocks.GeminiWebClient.assert_called_once_with(
        session_manager=mocks.gemini_session,
        fallback_client=None,
        response_timeout_sec=90.0,
    )
    assert mocks.DataGatherer.call_args.kwargs["grok_client"] is mocks.grok_web
    assert mocks.DataGatherer.call_args.kwargs["gemini_client"] is mocks.gemini_web
    assert mocks.DataGatherer.call_args.kwargs["grok_fallback_fail_fast"] is True
    assert mocks.DataGatherer.call_args.kwargs["gemini_search_fail_fast"] is True


def test_drain_bus_loop_calls_drain_until_stop() -> None:
    bus = MagicMock()

    async def _run() -> None:
        stop_event = asyncio.Event()

        async def _stop_soon() -> None:
            await asyncio.sleep(0.05)
            stop_event.set()

        await asyncio.gather(
            _drain_bus_loop(bus, stop_event, interval=0.01),
            _stop_soon(),
        )

    asyncio.run(_run())
    assert bus.drain.call_count >= 3


def test_live_scan_now_command_resets_circuits_and_wakes_scan() -> None:
    runtime = MagicMock()
    runtime.trigger_scan_now.return_value = {
        "scan_enabled": True,
        "reset_providers": ["gemini", "grok"],
        "wake_signal_sent": True,
    }
    runtime._provider_circuit_snapshot.return_value = {"grok": {"open": False}, "gemini": {"open": False}}

    reply = _build_live_command_handlers(runtime)["scan_now"]([])

    runtime.trigger_scan_now.assert_called_once_with(reset_provider_circuits=True)
    assert "Manual scan triggered" in reply
    assert "GEMINI, GROK" in reply
    assert "scan wake signal: sent" in reply


def test_live_provider_reset_command_accepts_provider_arg() -> None:
    runtime = MagicMock()
    runtime.reset_provider_circuit.return_value = {"grok": object()}
    runtime._provider_circuit_snapshot.side_effect = [
        {"grok": {"open": True}, "gemini": {"open": False}},
        {"grok": {"open": False}, "gemini": {"open": False}},
    ]

    reply = _build_live_command_handlers(runtime)["provider_reset"](["grok"])

    runtime.reset_provider_circuit.assert_called_once_with("grok")
    assert "Provider circuit reset" in reply
    assert "GROK" in reply


def test_live_scan_now_command_shows_no_open_circuit_when_nothing_reset() -> None:
    runtime = MagicMock()
    runtime.trigger_scan_now.return_value = {
        "scan_enabled": True,
        "reset_providers": [],
        "wake_signal_sent": True,
    }
    runtime._provider_circuit_snapshot.return_value = {"grok": {"open": False}, "gemini": {"open": False}}

    reply = _build_live_command_handlers(runtime)["scan_now"]([])

    assert "Provider circuits reset: no open circuit" in reply


def test_live_provider_reset_command_shows_no_open_circuit_when_nothing_reset() -> None:
    runtime = MagicMock()
    runtime.reset_provider_circuit.return_value = {}
    runtime._provider_circuit_snapshot.side_effect = [
        {"grok": {"open": False}, "gemini": {"open": False}},
        {"grok": {"open": False}, "gemini": {"open": False}},
    ]

    reply = _build_live_command_handlers(runtime)["provider_reset"](["all"])

    assert "Reset: no open circuit" in reply


def test_live_balance_command_returns_account_snapshot() -> None:
    runtime = MagicMock()
    runtime._dynamo_reader.get_account_balance_allowance.return_value = {
        "account_balance": 123.456,
        "account_allowance": 1000.0,
        "wallet_balance": 120.0,
        "clob_balance": 80.0,
    }

    reply = _build_live_command_handlers(runtime)["balance"]([])

    assert "Account balance" in reply
    assert "Balance: 123.46 USDC" in reply
    assert "Allowance: 1000.00 USDC" in reply
    assert "Wallet: 120.00 USDC" in reply
    assert "CLOB: 80.00 USDC" in reply


def test_live_balance_command_handles_unavailable_payload() -> None:
    runtime = MagicMock()
    runtime._dynamo_reader.get_account_balance_allowance.return_value = None

    reply = _build_live_command_handlers(runtime)["balance"]([])

    assert "Account balance" in reply
    assert "Status: unavailable" in reply


def test_live_status_command_combines_scan_state_and_balance() -> None:
    runtime = MagicMock()
    runtime.is_scan_enabled.return_value = True
    runtime._provider_circuit_snapshot.return_value = {
        "grok": {"open": False},
        "gemini": {"open": True, "reason": "rate_limited", "retry_after_sec": 600},
    }
    runtime._dynamo_reader.get_account_balance_allowance.return_value = {
        "account_balance": 123.456,
        "account_allowance": 1000.0,
        "wallet_balance": 120.0,
        "clob_balance": 80.0,
    }

    reply = _build_live_command_handlers(runtime)["status"]([])

    assert "[LIVE-BOT] Status" in reply
    assert "Scan enabled: True" in reply
    assert "GROK: IDLE" in reply
    assert "GEMINI: LOCKED rate_limited retry=10m" in reply
    assert "Balance: 123.46 USDC" in reply
    assert "Allowance: 1000.00 USDC" in reply
    assert "Wallet: 120.00 USDC" in reply
    assert "CLOB: 80.00 USDC" in reply
    assert "[LIVE-BOT] Account balance" not in reply


def test_live_prefilter_command_shows_current_state_when_no_args(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = MagicMock()
    monkeypatch.setattr(
        "src.live_trading.headless_commands._load_control_config_payload",
        lambda: {"fast_scan_enabled": True},
    )

    reply = _build_live_command_handlers(runtime)["prefilter"]([])

    assert "Pre-filter (FastScanner)" in reply
    assert "Current: on" in reply
    assert "Usage: /live prefilter on | /live prefilter off" in reply


def test_live_prefilter_command_persists_toggle(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = MagicMock()
    captured: dict[str, object] = {}

    def _write(payload: dict[str, object]) -> bool:
        captured["payload"] = payload
        return True

    monkeypatch.setattr("src.live_trading.headless_commands._write_control_config_patch", _write)

    reply = _build_live_command_handlers(runtime)["prefilter"](["off"])

    assert captured["payload"] == {"fast_scan_enabled": False}
    assert "Set: off" in reply
    assert "Change applies within 5 seconds." in reply


def test_live_prefilter_command_reports_persist_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = MagicMock()
    monkeypatch.setattr("src.live_trading.headless_commands._write_control_config_patch", lambda _patch: False)

    reply = _build_live_command_handlers(runtime)["prefilter"](["on"])

    assert "failed to persist control_config.yaml" in reply


def test_live_take_profit_command_shows_current_state_when_no_args(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = MagicMock()
    monkeypatch.setattr(
        "src.live_trading.headless_commands._load_control_config_payload",
        lambda: {"tp_pos_enabled": False},
    )

    reply = _build_live_command_handlers(runtime)["take_profit"]([])

    assert "Take profit" in reply
    assert "Current: off" in reply
    assert "Usage: /live take_profit on | /live take_profit off" in reply


def test_live_take_profit_command_persists_and_applies_toggle(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = MagicMock()
    tp_service = MagicMock()
    captured: dict[str, object] = {}

    def _write(payload: dict[str, object]) -> bool:
        captured["payload"] = payload
        return True

    monkeypatch.setattr("src.live_trading.headless_commands._write_control_config_patch", _write)

    reply = _build_live_command_handlers(runtime, tp_position_service=tp_service)["tp"](["on"])

    assert captured["payload"] == {"tp_pos_enabled": True}
    tp_service.apply_config.assert_called_once_with({"enabled": True})
    tp_service.set_scan_enabled.assert_called_once_with(True)
    assert "Set: on" in reply
    assert "Runtime: applied" in reply


def test_live_take_profit_command_reports_persist_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = MagicMock()
    tp_service = MagicMock()
    monkeypatch.setattr("src.live_trading.headless_commands._write_control_config_patch", lambda _patch: False)

    reply = _build_live_command_handlers(runtime, tp_position_service=tp_service)["take_profit"](["off"])

    tp_service.set_scan_enabled.assert_not_called()
    assert "failed to persist control_config.yaml" in reply


def test_main_starts_and_stops_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in _REQUIRED_KEYS:
        monkeypatch.setenv(key, "dummy")
    monkeypatch.setenv("GEMINI_TEXT_API_KEY", "single")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "deepseek")

    mock_runtime = MagicMock()
    enrichment_service = MagicMock()
    enrichment_service.astart = AsyncMock()
    enrichment_service.aclose = AsyncMock()

    async def _run() -> None:
        import src.live_trading.headless as h

        stop_event = asyncio.Event()
        stop_event.set()

        with (
            patch.object(h, "_build_enrichment_service", return_value=enrichment_service),
            patch.object(h, "_build_dynamo_reader", return_value=None),
            patch.object(h, "_build_open_orders_fetcher", return_value=None),
            patch.object(h, "_install_signal_handlers"),
            patch("src.live_trading.headless_runtime.asyncio.Event", side_effect=[stop_event]),
            patch("src.live_trading.runtime.LiveTradingRuntime", return_value=mock_runtime),
        ):
            await h.main()

    asyncio.run(_run())

    mock_runtime.start.assert_called_once()
    mock_runtime.set_scan_enabled.assert_called_once_with(True)
    mock_runtime.stop.assert_called_once()
    enrichment_service.astart.assert_awaited_once()
    enrichment_service.aclose.assert_awaited_once()


def test_main_sends_startup_failure_alert_when_bootstrap_fails() -> None:
    async def _run() -> None:
        import src.live_trading.headless as h

        notifier = MagicMock()
        notifier.enabled = True

        with patch.object(h, "_build_enrichment_service", side_effect=RuntimeError("boom")):
            with pytest.raises(RuntimeError, match="boom"):
                await h.main(notifier=notifier, validate_env=False)

        notifier.send_async.assert_called_once()
        notifier.flush.assert_called_once()

    asyncio.run(_run())


def test_main_wires_tp_service_into_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in _REQUIRED_KEYS:
        monkeypatch.setenv(key, "dummy")
    monkeypatch.setenv("GEMINI_TEXT_API_KEY", "single")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "deepseek")

    mock_runtime = MagicMock()
    runtime_ctor = MagicMock(return_value=mock_runtime)
    enrichment_service = MagicMock()
    enrichment_service.astart = AsyncMock()
    enrichment_service.aclose = AsyncMock()
    open_orders_fetcher = MagicMock()
    mock_tp_service = MagicMock()

    tp_config = {
        "enabled": True,
        "target_pct": 15.0,
        "slippage_pct": 1.0,
        "scan_interval_sec": 5,
        "retry_max": 3,
        "retry_backoff_sec": 1.0,
        "fast_scan_interval_ms": 250,
        "degraded_alert_sec": 60.0,
        "allow_stale_quote_close": True,
    }
    expected_funder_address = str(settings.polymarket_funder_address)

    async def _run() -> None:
        import src.live_trading.headless as h

        stop_event = asyncio.Event()
        stop_event.set()

        with (
            patch.object(h, "_build_enrichment_service", return_value=enrichment_service),
            patch.object(h, "_build_dynamo_reader", return_value=None),
            patch.object(h, "_build_open_orders_fetcher", return_value=open_orders_fetcher),
            patch.object(h, "_resolve_take_profit_runtime_config", return_value=tp_config),
            patch.object(h, "_install_signal_handlers"),
            patch("src.live_trading.headless_runtime.asyncio.Event", side_effect=[stop_event]),
            patch("src.execution.trades_reader.TradesReader.from_open_orders_fetcher", return_value=object()),
            patch("src.execution.positions_api_provider.PositionsApiProvider", return_value=object()),
            patch("src.execution.clob_client.CLOBClient", return_value=object()) as clob_ctor,
            patch("src.execution.order_builder.SignedOrderBuilder", return_value=object()) as order_builder_ctor,
            patch("src.execution.market_close_executor.MarketCloseExecutor", return_value=object()),
            patch("src.execution.position_take_profit_service.PositionTakeProfitService", return_value=mock_tp_service),
            patch("src.live_trading.runtime.LiveTradingRuntime", runtime_ctor),
        ):
            await h.main()

        assert clob_ctor.call_args.kwargs["funder_address"] == expected_funder_address
        assert order_builder_ctor.call_args.kwargs["funder_address"] == expected_funder_address

    asyncio.run(_run())

    mock_tp_service.apply_config.assert_called_once_with(tp_config)
    mock_tp_service.set_scan_enabled.assert_called_once_with(True)
    assert runtime_ctor.call_count == 1
    tp_cancelling = runtime_ctor.call_args.kwargs["tp_cancelling"]
    assert callable(tp_cancelling)
    mock_runtime.start.assert_called_once()
    mock_runtime.set_scan_enabled.assert_called_once_with(True)
    assert mock_tp_service.shutdown.call_count == 1
