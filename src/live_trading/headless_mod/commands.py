from __future__ import annotations

from typing import Any

import structlog

from src.live_trading.headless_mod.config import (
    _coerce_bool,
    _load_control_config_payload,
    _normalize_float,
    _write_control_config_patch,
)

logger = structlog.get_logger()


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


def _maybe_set_live_bot_commands(notifier: Any, chat_id: int | None) -> None:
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
