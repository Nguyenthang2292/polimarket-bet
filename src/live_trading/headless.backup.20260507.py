from __future__ import annotations

import asyncio
import logging
import threading
import os
from pathlib import Path
from typing import Any

import structlog

from src.gui.event_bus import AppEventBus
from src.multi_agent.bootstrap import (
    build_telegram_notifier as _bootstrap_build_telegram_notifier,
    install_signal_handlers as _bootstrap_install_signal_handlers,
    load_env as _bootstrap_load_env,
)
from src.notifications import TelegramNotifier
from src.observability.logging_setup import configure_logging

logger = structlog.get_logger()

_POLYMARKET_REQUIRED_KEYS: tuple[str, ...] = (
    "POLYMARKET_PRIVATE_KEY",
    "POLYMARKET_API_KEY",
    "POLYMARKET_API_SECRET",
    "POLYMARKET_API_PASSPHRASE",
    "POLYMARKET_FUNDER_ADDRESS",
)
# Backward-compatible alias for older tests/importers.
_REQUIRED_KEYS: tuple[str, ...] = _POLYMARKET_REQUIRED_KEYS
_DEFAULT_PROFILE_DIRS: dict[str, Path] = {
    "grok": Path("browser-profiles") / "grok",
    "gemini": Path("browser-profiles") / "gemini",
}
_DEFAULT_COOKIE_PATHS: dict[str, Path] = {
    "grok": Path(".cookies") / "grok.json",
    "gemini": Path(".cookies") / "gemini.json",
}


class _HeadlessSportsOnlyMarketClient:
    def __init__(self, client: Any) -> None:
        self._client = client

    async def fetch_sports_markets(self) -> list[Any]:
        return await self._client.fetch_sports_markets()


def _str_flag(name: str, default: bool = False) -> bool:
    val = str(os.getenv(name, "")).lower().strip()
    if not val:
        return default
    return val in ("true", "1", "yes", "on")


def _use_headless_grok() -> bool:
    return _str_flag("USE_HEADLESS_GROK", False)


def _use_headless_gemini() -> bool:
    return _str_flag("USE_HEADLESS_GEMINI", False)


def _grok_api_fallback_enabled() -> bool:
    return _str_flag("GROK_API_FALLBACK_ENABLED", False)


def _gemini_api_fallback_enabled() -> bool:
    return _str_flag("GEMINI_API_FALLBACK_ENABLED", False)


def _resolve_gemini_key_string() -> str:
    for var in ("GEMINI_API_KEYS", "GEMINI_TEXT_API_KEYS", "GEMINI_TEXT_API_KEY"):
        value = str(os.getenv(var, "")).strip()
        if value:
            return value
    return ""


def _float_env(name: str, default: float) -> float:
    val = str(os.getenv(name, "")).strip()
    if not val:
        return default
    try:
        return float(val)
    except ValueError:
        return default


def _int_env(name: str, default: int) -> int:
    val = str(os.getenv(name, "")).strip()
    if not val:
        return default
    try:
        return int(val)
    except ValueError:
        return default


def _normalize_int(
    value: Any,
    *,
    default: int,
    minimum: int,
    maximum: int,
) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        parsed = int(default)
    if parsed < minimum:
        return minimum
    if parsed > maximum:
        return maximum
    return parsed


def _normalize_float(
    value: Any,
    *,
    default: float,
    minimum: float,
    maximum: float,
) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        parsed = float(default)
    if parsed < minimum:
        return minimum
    if parsed > maximum:
        return maximum
    return parsed


def _load_control_config_payload() -> dict[str, Any]:
    import yaml

    candidates = [
        Path(str(os.getenv("CONTROL_CONFIG_PATH", "")).strip()) if str(os.getenv("CONTROL_CONFIG_PATH", "")).strip() else None,
        Path("control_config.yaml"),
        Path(__file__).resolve().parents[2] / "control_config.yaml",
    ]
    for candidate in candidates:
        if candidate is None:
            continue
        try:
            if not candidate.exists():
                continue
            raw = yaml.safe_load(candidate.read_text(encoding="utf-8")) or {}
            if isinstance(raw, dict):
                return raw
        except Exception as exc:
            logger.warning("headless.tp_config_load_failed", path=str(candidate), error=str(exc))
    return {}


def _write_control_config_patch(patch: dict[str, Any]) -> bool:
    import shutil
    import yaml

    candidates = [
        Path(str(os.getenv("CONTROL_CONFIG_PATH", "")).strip()) if str(os.getenv("CONTROL_CONFIG_PATH", "")).strip() else None,
        Path("control_config.yaml"),
        Path(__file__).resolve().parents[2] / "control_config.yaml",
    ]
    target: Path | None = None
    existing: dict[str, Any] = {}
    first_existing: Path | None = None

    for candidate in candidates:
        if candidate is None:
            continue
        if candidate.exists():
            if first_existing is None:
                first_existing = candidate
            try:
                raw = yaml.safe_load(candidate.read_text(encoding="utf-8")) or {}
                if isinstance(raw, dict):
                    existing = raw
                    target = candidate
                    break
            except Exception as exc:
                logger.warning("headless.control_config_load_failed", path=str(candidate), error=str(exc))
        elif target is None:
            target = candidate

    if target is None:
        target = first_existing or Path("control_config.yaml")

    merged = {**existing, **patch}
    tmp = target.with_suffix(".yaml.tmp")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(yaml.safe_dump(merged, allow_unicode=True, sort_keys=False), encoding="utf-8")
        shutil.move(str(tmp), str(target))
        return True
    except Exception as exc:
        logger.warning("headless.control_config_write_failed", path=str(target), error=str(exc))
        try:
            tmp.unlink(missing_ok=True)
        except Exception:
            pass
        return False


def _resolve_take_profit_runtime_config() -> dict[str, bool | float | int]:
    from src.config import settings

    config: dict[str, bool | float | int] = {
        "enabled": bool(settings.tp_pos_enabled),
        "target_pct": float(settings.tp_pos_target_pct),
        "slippage_pct": float(settings.tp_pos_slippage_pct),
        "scan_interval_sec": int(settings.tp_pos_scan_interval_sec),
        "retry_max": int(settings.tp_pos_retry_max),
        "retry_backoff_sec": float(settings.tp_pos_retry_backoff_sec),
        "fast_scan_interval_ms": int(settings.tp_pos_fast_scan_interval_ms),
        "degraded_alert_sec": float(settings.tp_pos_degraded_alert_sec),
        "allow_stale_quote_close": bool(settings.tp_pos_allow_stale_quote_close),
    }
    payload = _load_control_config_payload()

    if not isinstance(payload, dict):
        payload = {}

    config["enabled"] = bool(payload.get("tp_pos_enabled", config["enabled"]))
    config["target_pct"] = _normalize_float(
        payload.get("tp_pos_target_pct", config["target_pct"]),
        default=float(config["target_pct"]),
        minimum=0.1,
        maximum=1000.0,
    )
    config["slippage_pct"] = _normalize_float(
        payload.get("tp_pos_slippage_pct", config["slippage_pct"]),
        default=float(config["slippage_pct"]),
        minimum=0.0,
        maximum=100.0,
    )
    config["scan_interval_sec"] = _normalize_int(
        payload.get("tp_pos_scan_interval_sec", config["scan_interval_sec"]),
        default=int(config["scan_interval_sec"]),
        minimum=1,
        maximum=300,
    )
    config["retry_max"] = _normalize_int(
        payload.get("tp_pos_retry_max", config["retry_max"]),
        default=int(config["retry_max"]),
        minimum=1,
        maximum=20,
    )
    config["retry_backoff_sec"] = _normalize_float(
        payload.get("tp_pos_retry_backoff_sec", config["retry_backoff_sec"]),
        default=float(config["retry_backoff_sec"]),
        minimum=0.1,
        maximum=60.0,
    )
    config["fast_scan_interval_ms"] = _normalize_int(
        payload.get("tp_pos_fast_scan_interval_ms", config["fast_scan_interval_ms"]),
        default=int(config["fast_scan_interval_ms"]),
        minimum=100,
        maximum=3000,
    )
    config["degraded_alert_sec"] = _normalize_float(
        payload.get("tp_pos_degraded_alert_sec", config["degraded_alert_sec"]),
        default=float(config["degraded_alert_sec"]),
        minimum=5.0,
        maximum=3600.0,
    )
    config["allow_stale_quote_close"] = bool(
        payload.get("tp_pos_allow_stale_quote_close", config["allow_stale_quote_close"])
    )

    if "tp_tiers" in payload:
        config["tp_tiers"] = payload["tp_tiers"]

    settings.tp_pos_enabled = bool(config["enabled"])
    settings.tp_pos_target_pct = float(config["target_pct"])
    settings.tp_pos_slippage_pct = float(config["slippage_pct"])
    settings.tp_pos_scan_interval_sec = int(config["scan_interval_sec"])
    settings.tp_pos_retry_max = int(config["retry_max"])
    settings.tp_pos_retry_backoff_sec = float(config["retry_backoff_sec"])
    settings.tp_pos_fast_scan_interval_ms = int(config["fast_scan_interval_ms"])
    settings.tp_pos_degraded_alert_sec = float(config["degraded_alert_sec"])
    settings.tp_pos_allow_stale_quote_close = bool(config["allow_stale_quote_close"])

    return config


def _coerce_bool(value: Any, *, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    if isinstance(value, (int, float)):
        return value != 0
    text = str(value).strip().lower()
    if not text:
        return default
    if text in {"true", "1", "yes", "on"}:
        return True
    if text in {"false", "0", "no", "off"}:
        return False
    return default


def _resolve_fast_scan_enabled(default_enabled: bool) -> tuple[bool, bool]:
    payload = _load_control_config_payload()
    if isinstance(payload, dict) and "fast_scan_enabled" in payload:
        return _coerce_bool(payload.get("fast_scan_enabled"), default=bool(default_enabled)), True
    return bool(default_enabled), False


def _resolve_order_cap_from_control_config(default: float) -> tuple[float, bool]:
    payload = _load_control_config_payload()
    if isinstance(payload, dict) and "order_max_usdc" in payload:
        cap = _normalize_float(
            payload["order_max_usdc"],
            default=default,
            minimum=0.0,
            maximum=1_000_000.0,
        )
        return cap, True
    return default, False


async def _run_order_cap_controller(
    *,
    stop_event: asyncio.Event,
    poll_sec: float = 5.0,
) -> None:
    from src.config import settings as _settings

    active_cap: float | None = None
    delay = max(float(poll_sec), 0.5)
    default_cap = float(getattr(_settings, "order_max_usdc", 500.0))
    while not stop_event.is_set():
        cap, from_control = _resolve_order_cap_from_control_config(default_cap)
        if cap != active_cap:
            _settings.order_max_usdc = cap
            logger.info(
                "headless.order_cap_updated",
                order_max_usdc=cap,
                source="control_config" if from_control else "settings",
            )
            active_cap = cap
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=delay)
        except asyncio.TimeoutError:
            continue


async def _cancel_fast_scan_task(task: asyncio.Task[None] | None) -> None:
    if task is None:
        return
    task.cancel()
    try:
        await task
    except (asyncio.CancelledError, Exception):
        pass


async def _run_fast_scan_controller(
    *,
    stop_event: asyncio.Event,
    fast_scanner: Any,
    default_enabled: bool,
    poll_sec: float = 5.0,
) -> None:
    fast_scan_task: asyncio.Task[None] | None = None
    active_enabled: bool | None = None
    active_from_control: bool | None = None
    delay = max(float(poll_sec), 0.5)
    try:
        while not stop_event.is_set():
            enabled, from_control = _resolve_fast_scan_enabled(default_enabled)
            if (
                enabled != active_enabled
                or from_control != active_from_control
                or (enabled and (fast_scan_task is None or fast_scan_task.done()))
            ):
                if enabled:
                    if fast_scan_task is None or fast_scan_task.done():
                        fast_scan_task = asyncio.create_task(
                            fast_scanner.run(stop_event),
                            name="fast-scanner",
                        )
                    logger.info(
                        "headless.fast_scan_enabled",
                        enabled=True,
                        source="control_config" if from_control else "settings",
                    )
                else:
                    await _cancel_fast_scan_task(fast_scan_task)
                    fast_scan_task = None
                    logger.info(
                        "headless.fast_scan_enabled",
                        enabled=False,
                        source="control_config" if from_control else "settings",
                    )
                active_enabled = enabled
                active_from_control = from_control
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=delay)
            except asyncio.TimeoutError:
                continue
    finally:
        await _cancel_fast_scan_task(fast_scan_task)


def _resolve_web_client_headless() -> bool:
    # Browser mode defaults to headed Chrome so EC2/container runs through the
    # Xvfb virtual display path unless explicitly overridden.
    return _str_flag("WEB_CLIENT_HEADLESS", False)


def _resolve_profile_dir(provider: str) -> Path | None:
    env_name = "GROK_PROFILE_DIR" if provider == "grok" else "GEMINI_PROFILE_DIR"
    raw = str(os.getenv(env_name, "")).strip()
    if raw:
        return Path(raw)
    return _DEFAULT_PROFILE_DIRS[provider]


def _resolve_cookie_path(provider: str) -> Path:
    env_name = "GROK_COOKIE_PATH" if provider == "grok" else "GEMINI_COOKIE_PATH"
    raw = str(os.getenv(env_name, "")).strip()
    if raw:
        return Path(raw)
    return _DEFAULT_COOKIE_PATHS[provider]


def _resolve_scan_interval() -> float:
    from src.config import settings
    if _use_headless_grok() or _use_headless_gemini():
        return max(_float_env("HEADLESS_SCAN_INTERVAL_SEC", 600.0), 300.0)
    return float(settings.scan_interval_sec)


def _telegram_command_listener_enabled() -> bool:
    explicit = str(os.getenv("TELEGRAM_COMMAND_LISTENER_ENABLED", "")).strip()
    if explicit:
        return _str_flag("TELEGRAM_COMMAND_LISTENER_ENABLED", True)
    router_enabled = str(os.getenv("TELEGRAM_COMMAND_ROUTER_ENABLED", "")).strip()
    if router_enabled:
        # When command router is enabled (sidecar mode), this runtime should not poll getUpdates.
        return not _str_flag("TELEGRAM_COMMAND_ROUTER_ENABLED", False)
    return True


def _resolve_grok_extract_timeout_sec() -> float | None:
    raw = str(os.getenv("GROK_EXTRACT_TIMEOUT_SEC", "")).strip()
    if raw:
        try:
            value = float(raw)
        except ValueError:
            value = 0.0
        return value if value > 0 else None
    if _use_headless_grok():
        # Browser-backed Grok extraction performs a search-grounded request and
        # then a JSON extraction request; the API default timeout is too tight.
        return max(_float_env("WEB_CLIENT_TIMEOUT_SEC", 90.0) * 2.0 + 30.0, 180.0)
    return 45.0


def _resolve_gemini_search_timeout_sec() -> float | None:
    raw = str(os.getenv("GEMINI_SEARCH_TIMEOUT_SEC", "")).strip()
    if raw:
        try:
            value = float(raw)
        except ValueError:
            value = 0.0
        return value if value > 0 else None
    if _use_headless_gemini():
        # Browser-backed Gemini has separate navigation, composer, response, and
        # cleanup stages. Keep the outer DataGatherer budget larger than the
        # web-client response timeout so the client can emit stage-specific
        # failures instead of being cancelled at exactly 150s.
        return max(_float_env("WEB_CLIENT_TIMEOUT_SEC", 90.0) + 120.0, 210.0)
    return None


def _validate_env() -> None:
    # 1. Polymarket keys are always required
    missing_poly = [key for key in _POLYMARKET_REQUIRED_KEYS if not str(os.getenv(key, "")).strip()]
    if missing_poly:
        raise RuntimeError(f"Missing required Polymarket env keys: {', '.join(missing_poly)}")

    from src.config import settings

    if bool(settings.paper_mode):
        raise RuntimeError(
            "PAPER_MODE must be false for live headless trading. "
            "When PAPER_MODE=true the runtime stays up but skips every scan cycle."
        )

    # 2. Grok mode validation
    use_grok_web = _use_headless_grok()
    grok_fallback = _grok_api_fallback_enabled()
    grok_api_key = str(os.getenv("GROK_API_KEY", "")).strip()

    if not use_grok_web:
        # API-only mode
        if not grok_api_key:
            raise RuntimeError("GROK_API_KEY is required for API-only mode (USE_HEADLESS_GROK=false)")
    else:
        # Browser mode
        if grok_fallback:
            raise RuntimeError(
                "GROK_API_FALLBACK_ENABLED is disabled for live headless web-client mode. "
                "Refresh Grok login through EC2 noVNC, or set USE_HEADLESS_GROK=false and redeploy intentionally."
            )

    # 3. Gemini mode validation
    use_gemini_web = _use_headless_gemini()
    gemini_fallback = _gemini_api_fallback_enabled()
    gemini_key_string = _resolve_gemini_key_string()

    if not use_gemini_web:
        # API-only mode
        if not gemini_key_string:
            raise RuntimeError(
                "Gemini key is required for API-only mode (USE_HEADLESS_GEMINI=false). "
                "Set GEMINI_API_KEYS, GEMINI_TEXT_API_KEYS, or GEMINI_TEXT_API_KEY"
            )
    else:
        # Browser mode
        if gemini_fallback:
            raise RuntimeError(
                "GEMINI_API_FALLBACK_ENABLED is disabled for live headless web-client mode. "
                "Refresh Gemini login through EC2 noVNC, or set USE_HEADLESS_GEMINI=false and redeploy intentionally."
            )


async def _drain_bus_loop(
    bus: AppEventBus,
    stop_event: asyncio.Event,
    interval: float = 0.1,
) -> None:
    delay = max(float(interval), 0.01)
    while not stop_event.is_set():
        bus.drain()
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=delay)
        except TimeoutError:
            continue
    bus.drain()


def _log_signal(payload: dict[str, Any] | None) -> None:
    if not payload:
        return
    logger.info(
        "headless.live_signal",
        # core decision
        market_id=payload.get("market_id"),
        action=payload.get("action"),
        phase=payload.get("phase"),
        side=payload.get("side"),
        stake_usdc=payload.get("stake_usdc"),
        sizing_mode=payload.get("sizing_mode"),
        # EV / mispricing
        edge_score=payload.get("edge_score"),
        final_confidence=payload.get("final_confidence"),
        # signal probabilities
        effective_yes_prob=payload.get("effective_yes_probability"),
        predicted_yes_prob=payload.get("predicted_yes_probability"),
        market_yes_prob=payload.get("market_yes_probability"),
        agreement=payload.get("agreement_ratio"),
        confidence=payload.get("confidence_score"),
        # Bayesian
        bayes_prior=payload.get("bayesian_prior_yes_probability"),
        bayes_posterior=payload.get("bayesian_posterior_yes_probability"),
        bayes_lr=payload.get("bayesian_likelihood_ratio"),
        bayes_adj_lr=payload.get("bayesian_adjusted_likelihood_ratio"),
        bayes_reliability=payload.get("bayesian_reliability"),
        bayes_updates=payload.get("bayesian_update_count"),
        bayes_duplicate=payload.get("bayesian_duplicate_evidence"),
        bayes_capped=payload.get("bayesian_posterior_capped"),
        # Nash
        execution_role=payload.get("execution_role"),
        market_category=payload.get("market_category"),
        nash_crowd_regime=payload.get("nash_crowd_regime"),
        nash_contrarian=payload.get("nash_contrarian"),
        nash_target_maker=payload.get("nash_target_maker_ratio"),
        nash_observed_maker=payload.get("nash_observed_maker_ratio"),
        nash_reason=payload.get("nash_reason"),
        # enrichment
        enrichment_status=payload.get("enrichment_status"),
        degraded=payload.get("degraded"),
        fallback_used=payload.get("fallback_used"),
        # execution result
        success=payload.get("success"),
        order_id=payload.get("order_id"),
        order_status=payload.get("order_status"),
        error_message=payload.get("error_message"),
        summary=payload.get("summary"),
    )


def _log_status(payload: dict[str, Any] | None) -> None:
    if not payload:
        return
    logger.info(
        "headless.live_status",
        engine_state=payload.get("engine_state"),
        scan_state=payload.get("scan_state"),
        grok_status=payload.get("grok_status"),
        gemini_status=payload.get("gemini_status"),
    )


def _build_enrichment_service():
    from src.config import settings
    from src.enrichment.data_gatherer import DataGatherer
    from typing import cast
    from src.enrichment.enrichment_service import EnrichmentService
    from src.enrichment.gemini_text_client import GeminiTextClient
    from src.enrichment.grok_client import GrokClient
    from src.enrichment.pytrends_adapter import PyTrendsAdapter
    from src.enrichment.rotating_gemini_client import RotatingGeminiClient
    from src.enrichment.serp_client import SerpApiClient
    from src.enrichment.dual_signal_extractor import DualSignalExtractor
    from src.enrichment.signal_extractor import SignalExtractor
    from src.enrichment.provider_breaker_instances import build_circuit_breaker
    from src.enrichment.web_session_manager import WebSessionManager
    from src.enrichment.grok_web_client import GrokWebClient
    from src.enrichment.gemini_web_client import GeminiWebClient
    from src.enrichment.protocols import GrokLike, GeminiLike

    class _NullPublisher:
        def publish(self, _event: object) -> None:
            return None

    gemini_key_string = _resolve_gemini_key_string()
    
    # Base API clients are used only in explicit API-only mode. Live browser mode
    # must fail loudly so the operator refreshes EC2 web sessions instead of
    # silently trading on a different data path.
    gemini_api_client = None
    if not _use_headless_gemini():
        gemini_api_client = (
            RotatingGeminiClient.from_key_string(
                gemini_key_string,
                model=str(settings.gemini_text_model),
            )
            if "," in gemini_key_string
            else GeminiTextClient(
                api_key=gemini_key_string,
                model=str(settings.gemini_text_model),
            )
        )

    grok_api_client = None
    if not _use_headless_grok():
        grok_api_client = GrokClient(
            api_key=settings.grok_api_key,
            base_url=settings.grok_base_url,
            timeout=settings.grok_timeout,
            max_retries=settings.grok_max_retries,
        )

    # Web clients
    grok_client = grok_api_client
    if _use_headless_grok():
        grok_session = WebSessionManager(
            provider="grok",
            cookie_path=_resolve_cookie_path("grok"),
            profile_dir=_resolve_profile_dir("grok"),
            base_url="https://grok.com",
            headless=_resolve_web_client_headless(),
            stealth=True,
            conv_cleanup_every_n=_int_env("CONV_CLEANUP_EVERY_N", 20),
            conv_keep_last_n=_int_env("CONV_KEEP_LAST_N", 3),
        )
        grok_client = GrokWebClient(
            session_manager=grok_session,
            fallback_client=None,
            response_timeout_sec=_float_env("WEB_CLIENT_TIMEOUT_SEC", 90.0),
        )

    gemini_client = gemini_api_client
    if _use_headless_gemini():
        gemini_session = WebSessionManager(
            provider="gemini",
            cookie_path=_resolve_cookie_path("gemini"),
            profile_dir=_resolve_profile_dir("gemini"),
            base_url="https://gemini.google.com",
            headless=_resolve_web_client_headless(),
            stealth=True,
            conv_cleanup_every_n=_int_env("CONV_CLEANUP_EVERY_N", 20),
            conv_keep_last_n=_int_env("CONV_KEEP_LAST_N", 3),
        )
        gemini_client = GeminiWebClient(
            session_manager=gemini_session,
            fallback_client=None,
            response_timeout_sec=_float_env("WEB_CLIENT_TIMEOUT_SEC", 90.0),
        )

    serp_client = SerpApiClient(
        api_key=settings.serpapi_api_key,
        max_results=settings.serpapi_max_results,
        timeout=settings.serpapi_timeout,
    )
    pytrends_adapter = PyTrendsAdapter(
        alpha_api_key=settings.google_trends_alpha_api_key,
        alpha_bearer_token=settings.google_trends_alpha_bearer_token,
    )
    provider_circuit = build_circuit_breaker() if settings.provider_circuit_enabled else None

    data_gatherer = DataGatherer(
        serp_client=serp_client,
        grok_client=cast(GrokLike, grok_client),
        pytrends_adapter=pytrends_adapter,
        gemini_client=cast(GeminiLike | None, gemini_client),
        grok_search_max_results=settings.grok_search_max_results,
        serp_min_results_for_primary=settings.serpapi_min_results_for_primary,
        serp_min_relevance_for_primary=settings.serpapi_min_relevance_for_primary,
        provider_circuit=provider_circuit,
        gemini_search_timeout_sec=_resolve_gemini_search_timeout_sec(),
        gemini_search_fail_fast=_use_headless_gemini(),
        grok_fallback_fail_fast=_use_headless_grok(),
    )
    gemini_extractor = SignalExtractor(
        gemini_client=cast(GeminiLike, gemini_client),
        provider_circuit=provider_circuit,
    )
    extractor = DualSignalExtractor(
        gemini_extractor=gemini_extractor,
        grok_client=cast(GrokLike, grok_client),
        grok_search_max_results=settings.grok_search_max_results,
        grok_extract_timeout_sec=_resolve_grok_extract_timeout_sec(),
        provider_circuit=provider_circuit,
    )
    return EnrichmentService(
        data_gatherer=data_gatherer,
        extractor=extractor,
        publisher=_NullPublisher(),
        table=None,
        event_bus=None,
        signal_cache_ttl_sec=settings.signal_cache_ttl_sec,
        enrichment_backoff_ttl_sec=settings.enrichment_backoff_ttl_sec,
        provider_circuit=provider_circuit,
    )


def _build_dynamo_reader():
    from src.config import settings

    try:
        from src.gui.models.dynamo_reader import DynamoReader

        return DynamoReader(
            table_prefix=settings.dynamodb_table_prefix,
            region=settings.aws_region,
            polymarket_host=settings.polymarket_host,
            polymarket_api_key=settings.polymarket_api_key,
            polymarket_api_secret=settings.polymarket_api_secret,
            polymarket_api_passphrase=settings.polymarket_api_passphrase,
            polymarket_funder_address=settings.polymarket_funder_address,
            polymarket_private_key=settings.polymarket_private_key,
            polymarket_signature_type=settings.polymarket_signature_type,
            polygon_rpc_url=settings.polygon_rpc_url,
        )
    except Exception as exc:
        logger.warning("headless.dynamo_reader_unavailable", error=str(exc))
        return None


def _build_open_orders_fetcher():
    from src.config import settings

    try:
        from src.gui.models.open_orders_fetcher import OpenOrdersFetcher

        return OpenOrdersFetcher.from_runtime_settings(settings)
    except Exception as exc:
        logger.warning("headless.open_orders_fetcher_unavailable", error=str(exc))
        return None


def _resolve_polymarket_l2_auth_address(*, private_key: str, configured_funder_address: str) -> str:
    signer_address = ""
    normalized_funder = str(configured_funder_address or "").strip()
    normalized_private_key = str(private_key or "").strip()
    if normalized_private_key:
        try:
            from eth_account import Account

            signer_address = str(Account.from_key(normalized_private_key).address).strip()
        except Exception as exc:
            logger.warning("headless.polymarket_signer_address_resolve_failed", error=str(exc))
            signer_address = ""

    if (
        signer_address
        and normalized_funder
        and signer_address.lower() != normalized_funder.lower()
    ):
        logger.warning(
            "headless.polymarket_auth_address_mismatch",
            configured_funder_address=normalized_funder,
            signer_address=signer_address,
            selected_address=signer_address,
        )

    return signer_address or normalized_funder


def _install_signal_handlers(stop_event: asyncio.Event) -> None:
    _bootstrap_install_signal_handlers(stop_event, logger=logging.getLogger(__name__))


def _send_startup_failure_alert(notifier: TelegramNotifier | None, exc: BaseException) -> None:
    if notifier is None or not notifier.enabled:
        return
    notifier.send_async(
        "[LIVE-BOT] Startup failed\n"
        "Stage: bootstrap\n"
        f"Error: {type(exc).__name__}: {exc}",
        level="error",
    )
    notifier.flush(timeout_sec=3.0)


def _resolve_telegram_chat_id() -> int | None:
    raw = str(os.getenv("TELEGRAM_CHAT_ID") or "").strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def _build_live_command_handlers(runtime: Any, tp_position_service: Any | None = None) -> dict[str, Any]:
    from src.config import settings

    def _format_usdc(value: Any) -> str:
        if value is None:
            return "-"
        try:
            amount = float(value)
        except (TypeError, ValueError):
            return str(value)
        if amount == float("inf"):
            return "unlimited"
        return f"{amount:.2f}"

    def _fetch_balance_payload() -> dict[str, Any] | None:
        getter = getattr(runtime, "get_account_balance_allowance", None)
        if callable(getter):
            try:
                payload = getter()
            except Exception:
                payload = None
            if isinstance(payload, dict):
                return payload
        reader = getattr(runtime, "_dynamo_reader", None)
        if reader is None:
            return None
        reader_getter = getattr(reader, "get_account_balance_allowance", None)
        if not callable(reader_getter):
            return None
        try:
            payload = reader_getter()
        except Exception:
            payload = None
        return payload if isinstance(payload, dict) else None

    def _provider_names(value: Any) -> list[str]:
        if value is None:
            return []
        if isinstance(value, dict):
            return [str(item) for item in value.keys()]
        if isinstance(value, (list, tuple, set)):
            return [str(item) for item in value]
        return [str(value)]

    def _open_providers(snapshot: dict[str, Any] | Any) -> list[str]:
        if not isinstance(snapshot, dict):
            return []
        return sorted(
            str(provider)
            for provider, state in snapshot.items()
            if isinstance(state, dict) and bool(state.get("open"))
        )

    def _status(_args: list[str]) -> str:
        snapshot: Any = getattr(runtime, "_provider_circuit_snapshot", lambda: {})()
        lines = [
            "[LIVE-BOT] Status",
            f"Scan enabled: {bool(getattr(runtime, 'is_scan_enabled')())}",
        ]
        for provider in ("grok", "gemini"):
            item = snapshot.get(provider, {}) if isinstance(snapshot, dict) else {}
            if bool(item.get("open")):
                retry = float(item.get("retry_after_sec") or 0.0)
                lines.append(f"{provider.upper()}: LOCKED {item.get('reason') or '-'} retry={retry / 60.0:.0f}m")
            else:
                lines.append(f"{provider.upper()}: IDLE")
        return "\n".join(lines)

    def _status_full(_args: list[str]) -> str:
        scan_section = _status([])
        balance_section = _balance([])
        balance_lines = balance_section.splitlines()
        balance_body = "\n".join(balance_lines[1:]) if len(balance_lines) > 1 else ""
        if not balance_body:
            return scan_section
        return "\n".join([scan_section, "", balance_body])

    def _scan_now(_args: list[str]) -> str:
        trigger = getattr(runtime, "trigger_scan_now")
        result: Any = trigger(reset_provider_circuits=True)
        reset_providers = _provider_names(result.get("reset_providers") if isinstance(result, dict) else None)
        reset_text = ", ".join(str(item).upper() for item in reset_providers) if reset_providers else "no open circuit"
        scan_enabled = bool(result.get("scan_enabled")) if isinstance(result, dict) else False
        wake_signal_sent = bool(result.get("wake_signal_sent", True)) if isinstance(result, dict) else True
        logger.info(
            "live.manual_scan_command_received",
            scan_enabled=scan_enabled,
            wake_signal_sent=wake_signal_sent,
            reset_providers=sorted(reset_providers),
            open_providers_after=_open_providers(getattr(runtime, "_provider_circuit_snapshot", lambda: {})()),
        )
        return "\n".join(
            [
                "[LIVE-BOT] Manual scan triggered",
                f"Provider circuits reset: {reset_text}",
                f"Action: scan wake signal: {'sent' if wake_signal_sent else 'not_sent'}",
            ]
        )

    def _provider_reset(args: list[str]) -> str:
        raw_provider = str(args[0]).strip().lower() if args else "all"
        if raw_provider not in {"all", "grok", "gemini"}:
            return "Usage: /provider_reset [all|grok|gemini]"
        provider = None if raw_provider == "all" else raw_provider
        snapshot_before: Any = getattr(runtime, "_provider_circuit_snapshot", lambda: {})()
        reset_raw: Any = getattr(runtime, "reset_provider_circuit")(provider)
        snapshot_after: Any = getattr(runtime, "_provider_circuit_snapshot", lambda: {})()
        reset_providers = _provider_names(reset_raw)
        reset_text = ", ".join(str(item).upper() for item in reset_providers) if reset_providers else "no open circuit"
        logger.info(
            "live.manual_provider_reset_command_received",
            requested_provider=raw_provider,
            reset_providers=sorted(reset_providers),
            open_providers_before=_open_providers(snapshot_before),
            open_providers_after=_open_providers(snapshot_after),
        )
        return "\n".join(
            [
                "[LIVE-BOT] Provider circuit reset",
                f"Requested: {raw_provider.upper()}",
                f"Reset: {reset_text}",
            ]
        )

    def _help(_args: list[str]) -> str:
        return "\n".join(
            [
                "[LIVE-BOT] Commands",
                "/scan_now - reset provider circuits and wake the next scan immediately",
                "/provider_reset [all|grok|gemini] - clear provider circuit state only",
                "/status - show scan state + account balance",
                "/prefilter [on|off] - enable/disable FastScanner pre-filter",
                "/take_profit [on|off] - enable/disable take-profit scanner",
                "Aliases: /live_status (scan only), /balance (balance only)",
            ]
        )

    def _balance(_args: list[str]) -> str:
        payload = _fetch_balance_payload()
        if payload is None:
            return "\n".join(
                [
                    "[LIVE-BOT] Account balance",
                    "Status: unavailable",
                ]
            )
        balance = _format_usdc(payload.get("account_balance"))
        allowance = _format_usdc(payload.get("account_allowance"))
        wallet = _format_usdc(payload.get("wallet_balance"))
        clob = _format_usdc(payload.get("clob_balance"))
        return "\n".join(
            [
                "[LIVE-BOT] Account balance",
                f"Balance: {balance} USDC",
                f"Allowance: {allowance} USDC",
                f"Wallet: {wallet} USDC",
                f"CLOB: {clob} USDC",
            ]
        )

    def _prefilter(args: list[str]) -> str:
        raw = str(args[0]).strip().lower() if args else ""
        if raw not in {"on", "off"}:
            current_cfg = _load_control_config_payload()
            current_state = _coerce_bool(
                current_cfg.get("fast_scan_enabled"),
                default=bool(getattr(settings, "fast_scan_enabled", False)),
            )
            state_label = "on" if current_state else "off"
            return "\n".join(
                [
                    "[LIVE-BOT] Pre-filter (FastScanner)",
                    f"Current: {state_label}",
                    "Usage: /prefilter on | /prefilter off",
                ]
            )

        enabled = raw == "on"
        persisted = _write_control_config_patch({"fast_scan_enabled": enabled})
        if not persisted:
            return "\n".join(
                [
                    "[LIVE-BOT] Pre-filter (FastScanner)",
                    "Status: failed to persist control_config.yaml",
                ]
            )
        logger.info("live.telegram_prefilter_toggle", enabled=enabled)
        return "\n".join(
            [
                "[LIVE-BOT] Pre-filter (FastScanner)",
                f"Set: {'on' if enabled else 'off'}",
                "Change applies within 5 seconds.",
            ]
        )

    def _take_profit(args: list[str]) -> str:
        raw = str(args[0]).strip().lower() if args else ""
        if raw not in {"on", "off"}:
            current_cfg = _load_control_config_payload()
            current_state = _coerce_bool(
                current_cfg.get("tp_pos_enabled"),
                default=bool(getattr(settings, "tp_pos_enabled", False)),
            )
            service_state_getter = getattr(tp_position_service, "is_scan_enabled", None)
            if callable(service_state_getter):
                try:
                    current_state = bool(service_state_getter())
                except Exception as exc:
                    logger.warning("live.telegram_take_profit_status_failed", error=str(exc))
            state_label = "on" if current_state else "off"
            return "\n".join(
                [
                    "[LIVE-BOT] Take profit",
                    f"Current: {state_label}",
                    "Usage: /take_profit on | /take_profit off",
                    "Alias: /tp on | /tp off",
                ]
            )

        enabled = raw == "on"
        persisted = _write_control_config_patch({"tp_pos_enabled": enabled})
        if not persisted:
            return "\n".join(
                [
                    "[LIVE-BOT] Take profit",
                    "Status: failed to persist control_config.yaml",
                ]
            )

        runtime_status = "unavailable"
        if tp_position_service is not None:
            try:
                apply_config = getattr(tp_position_service, "apply_config", None)
                if callable(apply_config):
                    apply_config({"enabled": enabled})
                set_scan_enabled = getattr(tp_position_service, "set_scan_enabled", None)
                if callable(set_scan_enabled):
                    set_scan_enabled(enabled)
                    runtime_status = "applied"
            except Exception as exc:
                logger.warning("live.telegram_take_profit_toggle_failed", enabled=enabled, error=str(exc))
                runtime_status = "failed"

        logger.info("live.telegram_take_profit_toggle", enabled=enabled, runtime_status=runtime_status)
        return "\n".join(
            [
                "[LIVE-BOT] Take profit",
                f"Set: {'on' if enabled else 'off'}",
                f"Runtime: {runtime_status}",
                "Change persists in control_config.yaml.",
            ]
        )

    def _order_cap(args: list[str]) -> str:
        raw = str(args[0]).strip() if args else ""
        current_cfg = _load_control_config_payload()
        current_cap = _normalize_float(
            current_cfg.get("order_max_usdc", getattr(settings, "order_max_usdc", 500.0)),
            default=float(getattr(settings, "order_max_usdc", 500.0)),
            minimum=0.0,
            maximum=1_000_000.0,
        )
        if not raw:
            label = f"{current_cap:.2f} USDC" if current_cap > 0 else "disabled"
            return "\n".join([
                "[LIVE-BOT] Order max USDC cap",
                f"Current: {label}",
                "Usage: /order_cap <amount> | /order_cap 0 (disable)",
            ])
        try:
            new_cap = float(raw)
        except ValueError:
            return "Usage: /order_cap <amount> (e.g. /order_cap 500 or /order_cap 0)"
        if new_cap < 0:
            return "[LIVE-BOT] Order cap must be >= 0. Use 0 to disable."
        persisted = _write_control_config_patch({"order_max_usdc": new_cap})
        if not persisted:
            return "\n".join([
                "[LIVE-BOT] Order max USDC cap",
                "Status: failed to persist control_config.yaml",
            ])
        logger.info("live.telegram_order_cap_set", order_max_usdc=new_cap)
        label = f"{new_cap:.2f} USDC" if new_cap > 0 else "disabled"
        return "\n".join([
            "[LIVE-BOT] Order max USDC cap",
            f"Set: {label}",
            "Change applies within 5 seconds.",
        ])

    return {
        "scan_now": _scan_now,
        "provider_reset": _provider_reset,
        "status": _status_full,
        "live_status": _status,
        "balance": _balance,
        "prefilter": _prefilter,
        "take_profit": _take_profit,
        "tp": _take_profit,
        "order_cap": _order_cap,
        "help": _help,
    }


def _maybe_set_live_bot_commands(notifier: TelegramNotifier, chat_id: int | None) -> None:
    set_my_commands = getattr(notifier, "set_my_commands", None)
    if not callable(set_my_commands):
        return
    try:
        set_my_commands(
            [
                {"command": "scan_now", "description": "Reset provider circuits and scan now"},
                {"command": "provider_reset", "description": "Clear Grok/Gemini provider circuit"},
                {"command": "status", "description": "Show scan state + account balance"},
                {"command": "prefilter", "description": "Enable/disable FastScanner pre-filter"},
                {"command": "take_profit", "description": "Enable/disable take-profit scanner"},
                {"command": "order_cap", "description": "Get/set max USDC per order (0=disable)"},
            ],
            scope_chat_id=chat_id,
        )
    except Exception as exc:
        logger.warning("live_headless_set_bot_commands_failed", error=str(exc))


async def main(
    *,
    notifier: TelegramNotifier | None = None,
    validate_env: bool = True,
) -> None:
    if validate_env:
        _validate_env()

    from src.config import settings
    from src.ingestion.polymarket_client import PolymarketClient
    from src.live_trading.telegram_bridge import TelegramBridge
    from src.live_trading.runtime import LiveTradingRuntime

    bus: AppEventBus | None = None
    enrichment_service: Any | None = None
    stop_event: asyncio.Event | None = None
    drain_task: asyncio.Task[None] | None = None
    bridge: TelegramBridge | None = None
    summary_task: asyncio.Task[None] | None = None
    command_task: asyncio.Task[None] | None = None
    fast_scan_control_task: asyncio.Task[None] | None = None
    order_cap_control_task: asyncio.Task[None] | None = None
    runtime: LiveTradingRuntime | None = None
    tp_position_service: Any | None = None
    runtime_started = False
    try:
        bus = AppEventBus()
        bus.subscribe("LIVE_SIGNAL_EVENT", _log_signal)
        bus.subscribe("LIVE_STATUS", _log_status)

        enrichment_service = _build_enrichment_service()
        dynamo_reader = _build_dynamo_reader()
        open_orders_fetcher = _build_open_orders_fetcher()
        open_position_counter = (
            open_orders_fetcher.fetch_open_order_count
            if open_orders_fetcher is not None
            else None
        )
        tp_trades_reader = None
        if open_orders_fetcher is not None:
            from src.execution.trades_reader import TradesReader

            tp_trades_reader = TradesReader.from_open_orders_fetcher(open_orders_fetcher)

        if tp_trades_reader is not None:
            from src.execution.clob_client import CLOBClient
            from src.execution.market_close_executor import MarketCloseExecutor
            from src.execution.order_builder import SignedOrderBuilder
            from src.execution.position_take_profit_service import PositionTakeProfitService
            from src.execution.positions_api_provider import PositionsApiProvider

            tp_config = _resolve_take_profit_runtime_config()
            # TP order submission must use the configured funder/deposit wallet path.
            polymarket_auth_address = str(settings.polymarket_funder_address or "").strip()
            tp_wallet_provider = PositionsApiProvider(
                user_address=settings.polymarket_funder_address,
                clob_host=settings.polymarket_host,
                quote_stale_seconds=10.0,
            )
            tp_clob_client = CLOBClient(
                host=settings.polymarket_host,
                chain_id=settings.polymarket_chain_id,
                private_key=settings.polymarket_private_key,
                api_key=settings.polymarket_api_key,
                api_secret=settings.polymarket_api_secret,
                api_passphrase=settings.polymarket_api_passphrase,
                funder_address=polymarket_auth_address,
                signature_type=settings.polymarket_signature_type,
                dry_run=False,
            )
            tp_order_builder = SignedOrderBuilder(
                host=settings.polymarket_host,
                chain_id=settings.polymarket_chain_id,
                private_key=settings.polymarket_private_key,
                api_key=settings.polymarket_api_key,
                api_secret=settings.polymarket_api_secret,
                api_passphrase=settings.polymarket_api_passphrase,
                signature_type=settings.polymarket_signature_type,
                funder_address=polymarket_auth_address,
            )
            tp_close_executor = MarketCloseExecutor(
                clob_client=tp_clob_client,
                order_builder=tp_order_builder,
                event_bus=bus,
                slippage_pct=float(tp_config["slippage_pct"]),
                max_retries=int(tp_config["retry_max"]),
                retry_backoff_sec=float(tp_config["retry_backoff_sec"]),
            )
            tp_position_service = PositionTakeProfitService(
                wallet_provider=tp_wallet_provider,
                close_executor=tp_close_executor,
                event_bus=bus,
                enabled=bool(tp_config["enabled"]),
                target_pct=float(tp_config["target_pct"]),
                slippage_pct=float(tp_config["slippage_pct"]),
                scan_interval_sec=int(tp_config["scan_interval_sec"]),
                retry_max=int(tp_config["retry_max"]),
                retry_backoff_sec=float(tp_config["retry_backoff_sec"]),
            )
            tp_position_service.apply_config(tp_config)
            tp_position_service.set_scan_enabled(bool(tp_config["enabled"]))

        stop_event = asyncio.Event()
        _install_signal_handlers(stop_event)
        drain_task = asyncio.create_task(_drain_bus_loop(bus, stop_event))

        # Preflight startup for enrichment service (browser mode etc)
        await enrichment_service.astart()

        scan_interval = _resolve_scan_interval()

        # Pre-filter pipeline components (optional)
        from src.live_trading.prefilter_queue import PrefilterPriorityQueue
        from src.live_trading.market_snapshot_store import MarketSnapshotStore
        from src.live_trading.fast_scanner import FastScanner

        prefilter_queue = PrefilterPriorityQueue()
        snapshot_store = MarketSnapshotStore(
            max_snapshots_per_market=getattr(settings, "fast_scan_snapshot_window", 10),
        )
        market_client = _HeadlessSportsOnlyMarketClient(PolymarketClient())

        runtime = LiveTradingRuntime(
            bus=bus,
            tp_cancelling=tp_position_service.is_market_cancelling if tp_position_service is not None else None,
            iching_filter=None,
            market_client=market_client,
            enrichment_service=enrichment_service,
            dynamo_reader=dynamo_reader,
            open_position_counter=open_position_counter,
            poll_seconds=scan_interval,
            market_limit=settings.scan_market_limit,
            execution_market_cooldown_ttl_sec=settings.execution_market_cooldown_ttl_sec,
            execution_transient_cooldown_ttl_sec=settings.execution_transient_cooldown_ttl_sec,
            provider_circuit=getattr(enrichment_service, "provider_circuit", None),
            prefilter_queue=prefilter_queue,
        )
        if notifier is not None and notifier.enabled:
            bridge = TelegramBridge(
                notifier=notifier,
                summary_interval_sec=float(os.getenv("TELEGRAM_SUMMARY_INTERVAL_SEC", "900")),
                dynamo_reader=dynamo_reader,
                provider_circuit_alert_ttl_sec=settings.provider_circuit_alert_ttl_sec,
            )
            bridge.attach(bus)
            bridge.install_log_handler()
            summary_task = asyncio.create_task(bridge.run_summary_loop(stop_event))
            bot_token = str(os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
            chat_id = _resolve_telegram_chat_id()
            if bot_token and chat_id is not None and _telegram_command_listener_enabled():
                from src.notifications.telegram_command_listener import TelegramCommandListener

                _maybe_set_live_bot_commands(notifier, chat_id)
                listener = TelegramCommandListener(
                    bot_token=bot_token,
                    authorized_chat_id=chat_id,
                    notifier=notifier,
                    command_handlers=_build_live_command_handlers(runtime, tp_position_service=tp_position_service),
                )
                command_task = asyncio.create_task(listener.run(stop_event), name="live-telegram-commands")
                logger.info("live_headless_command_listener_started")
            elif bot_token and chat_id is not None:
                logger.info("live_headless_command_listener_disabled", reason="env_toggle")

        logger.info(
            "live_headless_starting",
            iching_filter=False,
            poll_seconds=scan_interval,
            market_limit=settings.scan_market_limit,
            use_headless_grok=_use_headless_grok(),
            use_headless_gemini=_use_headless_gemini(),
        )
        runtime.start()
        runtime.set_scan_enabled(True)
        fast_scanner = FastScanner(
            market_client=runtime._market_client,
            snapshot_store=snapshot_store,
            priority_queue=prefilter_queue,
            wake_deep_scan=lambda: getattr(runtime, "_wake_event", threading.Event()).set(),
            interval_sec=getattr(settings, "fast_scan_interval_sec", 60),
            flag_threshold=getattr(settings, "fast_scan_flag_threshold", 0.40),
            urgent_threshold=getattr(settings, "fast_scan_urgent_threshold", 0.70),
            price_delta_weight=getattr(settings, "fast_scan_price_delta_weight", 0.35),
            volume_spike_weight=getattr(settings, "fast_scan_volume_spike_weight", 0.30),
            event_proximity_weight=getattr(settings, "fast_scan_event_proximity_weight", 0.20),
            spread_compression_weight=getattr(settings, "fast_scan_spread_compression_weight", 0.15),
            price_delta_ceiling=getattr(settings, "fast_scan_price_delta_ceiling", 0.10),
            volume_spike_factor=getattr(settings, "fast_scan_volume_spike_factor", 1.0),
            countdown_bonus_enabled=bool(getattr(settings, "countdown_priority_enabled", False)),
            countdown_bonus_weight=0.15,
            countdown_imminent_minutes=getattr(settings, "countdown_imminent_minutes", 30.0),
            countdown_approaching_minutes=getattr(settings, "countdown_approaching_minutes", 60.0),
            countdown_upcoming_minutes=getattr(settings, "countdown_upcoming_minutes", 120.0),
            min_liquidity=getattr(settings, "fast_scan_min_liquidity", 10_000.0),
        )
        try:
            fast_scan_default_enabled = bool(getattr(settings, "fast_scan_enabled", False))
        except Exception:
            fast_scan_default_enabled = False
        fast_scan_control_task = asyncio.create_task(
            _run_fast_scan_controller(
                stop_event=stop_event,
                fast_scanner=fast_scanner,
                default_enabled=fast_scan_default_enabled,
            ),
            name="fast-scan-control",
        )
        order_cap_control_task = asyncio.create_task(
            _run_order_cap_controller(stop_event=stop_event),
            name="order-cap-control",
        )
        runtime_started = True
        await stop_event.wait()
    except Exception as exc:
        if not runtime_started:
            _send_startup_failure_alert(notifier, exc)
        raise
    finally:
        if bridge is not None:
            bridge.mark_shutdown_expected()
        if runtime_started and runtime is not None:
            logger.info("live_headless_stopping")
            runtime.stop()
        if tp_position_service is not None:
            tp_position_service.shutdown()

        # Shutdown enrichment service (close browsers etc)
        if enrichment_service is not None:
            try:
                await enrichment_service.aclose()
            except Exception as exc:
                logger.warning("live_headless_enrichment_aclose_failed", error=str(exc))

        if stop_event is not None:
            stop_event.set()
        if summary_task is not None:
            await summary_task
        if command_task is not None:
            await command_task
        if drain_task is not None:
            await drain_task
        if fast_scan_control_task is not None:
            await fast_scan_control_task
        if order_cap_control_task is not None:
            await order_cap_control_task
        if bridge is not None:
            bridge.uninstall_log_handler()
        if runtime_started:
            logger.info("live_headless_stopped")


def main_sync() -> None:
    _bootstrap_load_env()
    configure_logging()
    notifier = _bootstrap_build_telegram_notifier()
    try:
        _validate_env()
    except Exception as exc:
        _send_startup_failure_alert(notifier, exc)
        if notifier is not None and notifier.enabled:
            notifier.close()
        raise
    try:
        asyncio.run(main(notifier=notifier, validate_env=False))
    finally:
        if notifier is not None and notifier.enabled:
            notifier.flush(timeout_sec=3.0)
            notifier.close()


if __name__ == "__main__":
    main_sync()
