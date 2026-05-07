from __future__ import annotations

import asyncio
from typing import Any

from src.multi_agent.bootstrap import (
    build_telegram_notifier as _bootstrap_build_telegram_notifier,
    load_env as _bootstrap_load_env,
)
from src.notifications import TelegramNotifier
from src.observability.logging_setup import configure_logging

from src.live_trading.headless_builders import (
    _build_dynamo_reader,
    _build_enrichment_service,
    _build_open_orders_fetcher,
    _resolve_polymarket_l2_auth_address,
)
from src.live_trading.headless_commands import (
    _build_live_command_handlers,
    _maybe_set_live_bot_commands,
)
from src.live_trading.headless_config import (
    _DEFAULT_COOKIE_PATHS,
    _DEFAULT_PROFILE_DIRS,
    _POLYMARKET_REQUIRED_KEYS,
    _REQUIRED_KEYS,
    _coerce_bool,
    _float_env,
    _gemini_api_fallback_enabled,
    _grok_api_fallback_enabled,
    _int_env,
    _load_control_config_payload,
    _normalize_float,
    _normalize_int,
    _resolve_cookie_path,
    _resolve_fast_scan_enabled,
    _resolve_gemini_key_string,
    _resolve_gemini_search_timeout_sec,
    _resolve_grok_extract_timeout_sec,
    _resolve_order_cap_from_control_config,
    _resolve_profile_dir,
    _resolve_scan_interval,
    _resolve_take_profit_runtime_config,
    _resolve_telegram_chat_id,
    _resolve_web_client_headless,
    _str_flag,
    _telegram_command_listener_enabled,
    _use_headless_gemini,
    _use_headless_grok,
    _validate_env,
    _write_control_config_patch,
)
from src.live_trading.headless_runtime import HeadlessRuntimeDeps, run_headless_main
from src.live_trading.headless_runtime_helpers import (
    _cancel_fast_scan_task,
    _drain_bus_loop,
    _install_signal_handlers,
    _log_signal,
    _log_status,
    _run_fast_scan_controller,
    _run_order_cap_controller,
    _send_startup_failure_alert,
)


class _HeadlessSportsOnlyMarketClient:
    def __init__(self, client: Any) -> None:
        self._client = client

    async def fetch_sports_markets(self) -> list[Any]:
        return await self._client.fetch_sports_markets()


async def main(
    *,
    notifier: TelegramNotifier | None = None,
    validate_env: bool = True,
) -> None:
    deps = HeadlessRuntimeDeps(
        validate_env=_validate_env,
        log_signal=_log_signal,
        log_status=_log_status,
        build_enrichment_service=_build_enrichment_service,
        build_dynamo_reader=_build_dynamo_reader,
        build_open_orders_fetcher=_build_open_orders_fetcher,
        resolve_take_profit_runtime_config=_resolve_take_profit_runtime_config,
        install_signal_handlers=_install_signal_handlers,
        drain_bus_loop=_drain_bus_loop,
        resolve_scan_interval=_resolve_scan_interval,
        resolve_telegram_chat_id=_resolve_telegram_chat_id,
        telegram_command_listener_enabled=_telegram_command_listener_enabled,
        build_live_command_handlers=_build_live_command_handlers,
        maybe_set_live_bot_commands=_maybe_set_live_bot_commands,
        use_headless_grok=_use_headless_grok,
        use_headless_gemini=_use_headless_gemini,
        run_fast_scan_controller=_run_fast_scan_controller,
        run_order_cap_controller=_run_order_cap_controller,
        send_startup_failure_alert=_send_startup_failure_alert,
    )
    await run_headless_main(
        notifier=notifier,
        validate_env=validate_env,
        deps=deps,
        sports_only_market_client_factory=_HeadlessSportsOnlyMarketClient,
    )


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
