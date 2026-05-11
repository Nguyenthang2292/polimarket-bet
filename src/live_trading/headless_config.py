from __future__ import annotations

import importlib
import sys

from src.live_trading.headless_mod.config import (  # noqa: F401
	_apply_control_config_runtime_overrides,
	_coerce_bool,
	_float_env,
	_gemini_api_fallback_enabled,
	_int_env,
	_load_control_config_payload,
	_normalize_float,
	_normalize_int,
	_resolve_cookie_path,
	_resolve_deepseek_key_string,
	_resolve_fast_scan_enabled,
	_resolve_gemini_key_string,
	_resolve_gemini_search_timeout_sec,
	_resolve_grok_extract_timeout_sec,
	_resolve_order_cap_from_control_config,
	_resolve_profile_dir,
	_resolve_scan_interval,
	_resolve_take_profit_runtime_config,
	_resolve_web_client_headless,
	_sentiment_pipeline_enabled,
	_str_flag,
	_telegram_command_listener_enabled,
	_use_headless_gemini,
	_use_headless_grok,
	_use_headless_twitter,
	_validate_env,
	_write_control_config_patch,
)

_impl = importlib.import_module("src.live_trading.headless_mod.config")

sys.modules[__name__] = _impl

