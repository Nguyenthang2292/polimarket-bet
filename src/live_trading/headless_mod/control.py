from __future__ import annotations

import asyncio
import json
import os
import shutil
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

import structlog

logger = structlog.get_logger()

DEFAULT_CONTROL_SOCKET = "/run/polimarket/live-trading-control.sock"
DEFAULT_CONTROL_SOCKET_GROUP = "hermes"


@dataclass(frozen=True)
class LiveControlRequest:
    action: str
    version: int = 1
    request_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    args: dict[str, Any] = field(default_factory=dict)
    actor: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_json(cls, data: str) -> LiveControlRequest:
        payload = json.loads(data)
        return cls(
            version=payload.get("version", 1),
            request_id=payload.get("request_id", str(uuid.uuid4())),
            action=payload.get("action", ""),
            args=payload.get("args", {}),
            actor=payload.get("actor", {}),
        )


@dataclass(frozen=True)
class LiveControlResponse:
    ok: bool
    message: str
    version: int = 1
    request_id: str | None = None
    data: dict[str, Any] = field(default_factory=dict)
    error_code: str | None = None

    def to_json(self) -> str:
        return json.dumps(asdict(self)) + "\n"


@dataclass(frozen=True)
class LiveControlHandlerResult:
    message: str
    data: dict[str, Any] = field(default_factory=dict)

    def __str__(self) -> str:
        return self.message

    def __contains__(self, item: object) -> bool:
        return str(item) in self.message


class LiveControlHandlerError(ValueError):
    def __init__(self, message: str, *, error_code: str = "invalid_args") -> None:
        super().__init__(message)
        self.error_code = error_code


class LiveControlServer:
    def __init__(
        self,
        runtime: Any,
        tp_position_service: Any | None,
        socket_path: str | Path = DEFAULT_CONTROL_SOCKET,
    ) -> None:
        self._runtime = runtime
        self._tp_position_service = tp_position_service
        configured_socket = str(socket_path)
        if configured_socket == DEFAULT_CONTROL_SOCKET:
            configured_socket = os.getenv("LIVE_TRADING_CONTROL_SOCKET_PATH", DEFAULT_CONTROL_SOCKET)
        self._socket_path = Path(configured_socket)
        self._socket_group = str(os.getenv("LIVE_CONTROL_SOCKET_GROUP", DEFAULT_CONTROL_SOCKET_GROUP)).strip()
        self._server: asyncio.AbstractServer | None = None

        self._handlers = self._build_handlers()

    def _build_handlers(self) -> dict[str, Callable[[list[str]], str | LiveControlHandlerResult]]:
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
            getter = getattr(self._runtime, "get_account_balance_allowance", None)
            if callable(getter):
                try:
                    payload = getter()
                except Exception:
                    payload = None
                if isinstance(payload, dict):
                    return payload
            reader = getattr(self._runtime, "_dynamo_reader", None)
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

        def _status_payload() -> dict[str, Any]:
            snapshot: Any = getattr(self._runtime, "_provider_circuit_snapshot", lambda: {})()
            scan_enabled = bool(getattr(self._runtime, "is_scan_enabled")())
            balance_payload = _fetch_balance_payload() or {}
            raw_open_orders_count = getattr(self._runtime, "_last_open_orders_count", None)
            open_orders_count = raw_open_orders_count if isinstance(raw_open_orders_count, (int, float)) else None
            return {
                "engine_state": "RUNNING" if scan_enabled else "STOPPED",
                "scan_state": "IDLE" if scan_enabled else "STOPPED",
                "scan_enabled": scan_enabled,
                "provider_circuits": snapshot if isinstance(snapshot, dict) else {},
                "open_providers": _open_providers(snapshot),
                "open_orders_count": open_orders_count,
                "account_balance": balance_payload.get("account_balance"),
                "account_allowance": balance_payload.get("account_allowance"),
                "wallet_balance": balance_payload.get("wallet_balance"),
                "clob_balance": balance_payload.get("clob_balance"),
            }

        def _status(_args: list[str]) -> str:
            snapshot: Any = getattr(self._runtime, "_provider_circuit_snapshot", lambda: {})()
            lines = [
                "[LIVE-BOT] Status",
                f"Scan enabled: {bool(getattr(self._runtime, 'is_scan_enabled')())}",
            ]
            for provider in ("grok", "gemini"):
                item = snapshot.get(provider, {}) if isinstance(snapshot, dict) else {}
                if bool(item.get("open")):
                    retry = float(item.get("retry_after_sec") or 0.0)
                    lines.append(f"{provider.upper()}: LOCKED {item.get('reason') or '-'} retry={retry / 60.0:.0f}m")
                else:
                    lines.append(f"{provider.upper()}: IDLE")
            return "\n".join(lines)

        def _balance(_args: list[str]) -> str:
            payload = _fetch_balance_payload()
            if payload is None:
                return "[LIVE-BOT] Account balance\nStatus: unavailable"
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

        def _status_full(args: list[str]) -> LiveControlHandlerResult:
            scan_section = _status(args)
            balance_section = _balance(args)
            balance_lines = balance_section.splitlines()
            balance_body = "\n".join(balance_lines[1:]) if len(balance_lines) > 1 else ""
            if not balance_body:
                return LiveControlHandlerResult(message=scan_section, data=_status_payload())
            return LiveControlHandlerResult(message="\n".join([scan_section, "", balance_body]), data=_status_payload())

        def _scan_now(_args: list[str]) -> str:
            trigger = getattr(self._runtime, "trigger_scan_now")
            result: Any = trigger(reset_provider_circuits=True)
            reset_providers = _provider_names(result.get("reset_providers") if isinstance(result, dict) else None)
            reset_text = ", ".join(str(item).upper() for item in reset_providers) if reset_providers else "no open circuit"
            wake_signal_sent = bool(result.get("wake_signal_sent", True)) if isinstance(result, dict) else True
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
                raise LiveControlHandlerError("Usage: /live provider_reset [all|grok|gemini]")
            provider = None if raw_provider == "all" else raw_provider
            reset_raw: Any = getattr(self._runtime, "reset_provider_circuit")(provider)
            reset_providers = _provider_names(reset_raw)
            reset_text = ", ".join(str(item).upper() for item in reset_providers) if reset_providers else "no open circuit"
            return "\n".join(
                [
                    "[LIVE-BOT] Provider circuit reset",
                    f"Requested: {raw_provider.upper()}",
                    f"Reset: {reset_text}",
                ]
            )

        def _prefilter(args: list[str]) -> str:
            from src.live_trading.headless_commands import (
                _load_control_config_payload,
                _write_control_config_patch,
            )
            from src.live_trading.headless_mod.config import _coerce_bool
            raw = str(args[0]).strip().lower() if args else ""
            if raw not in {"on", "off"}:
                current_cfg = _load_control_config_payload()
                current_state = _coerce_bool(
                    current_cfg.get("fast_scan_enabled"),
                    default=bool(getattr(settings, "fast_scan_enabled", False)),
                )
                state_label = "on" if current_state else "off"
                message = "\n".join(
                    [
                        "[LIVE-BOT] Pre-filter (FastScanner)",
                        f"Current: {state_label}",
                        "Usage: /live prefilter on | /live prefilter off",
                    ]
                )
                return message

            enabled = raw == "on"
            if _write_control_config_patch({"fast_scan_enabled": enabled}):
                return "\n".join(
                    [
                        "[LIVE-BOT] Pre-filter (FastScanner)",
                        f"Set: {'on' if enabled else 'off'}",
                        "Change applies within 5 seconds.",
                    ]
                )
            return "[LIVE-BOT] Pre-filter (FastScanner)\nStatus: failed to persist control_config.yaml"

        def _take_profit(args: list[str]) -> str:
            from src.live_trading.headless_commands import (
                _load_control_config_payload,
                _write_control_config_patch,
            )
            from src.live_trading.headless_mod.config import _coerce_bool
            raw = str(args[0]).strip().lower() if args else ""
            if raw not in {"on", "off"}:
                current_cfg = _load_control_config_payload()
                current_state = _coerce_bool(
                    current_cfg.get("tp_pos_enabled"),
                    default=bool(getattr(settings, "tp_pos_enabled", False)),
                )
                service_state_getter = getattr(self._tp_position_service, "is_scan_enabled", None)
                if callable(service_state_getter):
                    try:
                        current_state = bool(service_state_getter())
                    except Exception:
                        pass
                state_label = "on" if current_state else "off"
                message = "\n".join(
                    [
                        "[LIVE-BOT] Take profit",
                        f"Current: {state_label}",
                        "Usage: /live take_profit on | /live take_profit off",
                    ]
                )
                return message

            enabled = raw == "on"
            if not _write_control_config_patch({"tp_pos_enabled": enabled}):
                return "[LIVE-BOT] Take profit\nStatus: failed to persist control_config.yaml"

            runtime_status = "unavailable"
            if self._tp_position_service is not None:
                try:
                    apply_config = getattr(self._tp_position_service, "apply_config", None)
                    if callable(apply_config):
                        apply_config({"enabled": enabled})
                    set_scan_enabled = getattr(self._tp_position_service, "set_scan_enabled", None)
                    if callable(set_scan_enabled):
                        set_scan_enabled(enabled)
                        runtime_status = "applied"
                except Exception as exc:
                    runtime_status = f"failed ({str(exc)})"

            return "\n".join(
                [
                    "[LIVE-BOT] Take profit",
                    f"Set: {'on' if enabled else 'off'}",
                    f"Runtime: {runtime_status}",
                    "Change persists in control_config.yaml.",
                ]
            )

        def _order_cap(args: list[str]) -> str:
            from src.live_trading.headless_commands import (
                _load_control_config_payload,
                _write_control_config_patch,
            )
            from src.live_trading.headless_mod.config import _control_config_value, _normalize_float
            raw = str(args[0]).strip() if args else ""
            if not raw:
                current_cfg = _load_control_config_payload()
                current_cap = _normalize_float(
                    _control_config_value(current_cfg, "order_max_usdc"),
                    default=float(getattr(settings, "order_max_usdc", 500.0)),
                    minimum=0.0,
                    maximum=1_000_000.0,
                )
                label = f"{current_cap:.2f} USDC" if current_cap > 0 else "disabled"
                return f"[LIVE-BOT] Order max USDC cap\nCurrent: {label}"

            try:
                new_cap = float(raw)
            except ValueError:
                raise LiveControlHandlerError("Usage: /live order_cap <amount>")
            
            if new_cap < 0:
                raise LiveControlHandlerError("[LIVE-BOT] Order cap must be >= 0")

            if _write_control_config_patch({"order_max_usdc": new_cap}):
                label = f"{new_cap:.2f} USDC" if new_cap > 0 else "disabled"
                return f"[LIVE-BOT] Order max USDC cap\nSet: {label}\nChange applies within 5 seconds."
            raise LiveControlHandlerError(
                "[LIVE-BOT] Order max USDC cap\nStatus: failed to persist control_config.yaml",
                error_code="persist_failed",
            )

        def _help(_args: list[str]) -> str:
            return (
                "[LIVE-BOT] Commands: "
                "/live status, /live balance, /live scan_now, /live provider_reset, "
                "/live prefilter, /live take_profit, /live order_cap"
            )

        return {
            "status": _status_full,
            "status_full": _status_full,
            "balance": _balance,
            "scan_now": _scan_now,
            "provider_reset": _provider_reset,
            "prefilter": _prefilter,
            "take_profit": _take_profit,
            "tp": _take_profit,
            "order_cap": _order_cap,
            "help": _help,
        }

    async def run(self, stop_event: asyncio.Event) -> None:
        if not hasattr(asyncio, "start_unix_server"):
            logger.warning("live_control_server.unsupported_platform", platform=os.name)
            await stop_event.wait()
            return

        try:
            if self._socket_path.exists():
                logger.info("live_control_server.removing_stale_socket", path=str(self._socket_path))
                self._socket_path.unlink()

            self._socket_path.parent.mkdir(parents=True, exist_ok=True)
            try:
                if self._socket_group:
                    shutil.chown(str(self._socket_path.parent), group=self._socket_group)
            except Exception as exc:
                logger.warning(
                    "live_control_server.parent_chown_failed",
                    path=str(self._socket_path.parent),
                    group=self._socket_group,
                    error=str(exc),
                )
            try:
                self._socket_path.parent.chmod(0o2770)
            except Exception as exc:
                logger.warning(
                    "live_control_server.parent_chmod_failed",
                    path=str(self._socket_path.parent),
                    error=str(exc),
                )

            self._server = await asyncio.start_unix_server(
                self._handle_client,
                path=str(self._socket_path),
            )
            server = self._server
            if server is None:
                raise RuntimeError("live control server failed to start")

            # Set socket permissions if possible
            try:
                if self._socket_group:
                    shutil.chown(str(self._socket_path), group=self._socket_group)
                # owner: polimarket, group: hermes, mode: 0660
                # We might not be able to set group to 'hermes' if it doesn't exist or we aren't root/polimarket
                # but we can at least set 0660.
                self._socket_path.chmod(0o660)
            except Exception as exc:
                logger.warning("live_control_server.chmod_failed", error=str(exc))

            logger.info("live_control_server.started", path=str(self._socket_path))

            async with server:
                # Wait for stop event
                await stop_event.wait()
        except Exception:
            logger.exception("live_control_server.failed")
        finally:
            if self._server:
                self._server.close()
                await self._server.wait_closed()
            if self._socket_path.exists():
                self._socket_path.unlink()
            logger.info("live_control_server.stopped")

    async def _handle_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            line = await reader.readline()
            if not line:
                return

            request = LiveControlRequest.from_json(line.decode("utf-8"))
            logger.info("live_control_server.request_received", action=request.action, request_id=request.request_id)

            response = await self._dispatch(request)
            writer.write(response.to_json().encode("utf-8"))
            await writer.drain()
        except Exception as exc:
            logger.exception("live_control_server.client_handler_failed")
            err_resp = LiveControlResponse(
                ok=False,
                error_code="internal_error",
                message=f"Internal error: {str(exc)}",
            )
            writer.write(err_resp.to_json().encode("utf-8"))
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    async def _dispatch(self, request: LiveControlRequest) -> LiveControlResponse:
        if request.version != 1:
            return LiveControlResponse(
                ok=False,
                request_id=request.request_id,
                error_code="unsupported_version",
                message=f"Unsupported live control protocol version: {request.version}",
            )

        action = request.action
        handler = self._handlers.get(action)
        if not handler:
            return LiveControlResponse(
                ok=False,
                request_id=request.request_id,
                error_code="unknown_action",
                message=f"Unknown action: {action}",
            )

        try:
            # Map args dict to list for backward compatibility with existing handlers
            args_list: list[str] = request.args.get("args_list", [])

            if asyncio.iscoroutinefunction(handler):
                handler_result = await handler(args_list)
            else:
                handler_result = handler(args_list)

            if isinstance(handler_result, LiveControlHandlerResult):
                message = handler_result.message
                data = {"action": action, **handler_result.data}
            else:
                message = str(handler_result)
                data = {"action": action}

            return LiveControlResponse(
                ok=True,
                request_id=request.request_id,
                message=message,
                data=data,
            )
        except LiveControlHandlerError as exc:
            return LiveControlResponse(
                ok=False,
                request_id=request.request_id,
                error_code=exc.error_code,
                message=str(exc),
            )
        except Exception as exc:
            logger.exception("live_control_server.handler_failed", action=action)
            return LiveControlResponse(
                ok=False,
                request_id=request.request_id,
                error_code="internal_error",
                message=f"Handler failed: {str(exc)}",
            )
