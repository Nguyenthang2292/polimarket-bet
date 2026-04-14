# pyright: reportAttributeAccessIssue=false, reportUnknownMemberType=false, reportUnknownArgumentType=false, reportUnknownVariableType=false, reportUnknownParameterType=false, reportUnknownLambdaType=false
from __future__ import annotations

import importlib
from datetime import datetime, timezone
from typing import Any, cast

from src.config import settings
from src.gui.panels.btc_auto_parts.btc_auto_constants import (
    BTCA_TP_INTERACTIVE_TAGS as _BTCA_TP_INTERACTIVE_TAGS,
    BTCA_TP_LOG_COLORS as _BTCA_TP_LOG_COLORS,
    BTCA_TP_TABLE_COLUMNS as _BTCA_TP_TABLE_COLUMNS,
    ERROR_TEXT_COLOR as _ERROR_TEXT_COLOR,
    MATRIX_TEXT_COLOR as _MATRIX_TEXT_COLOR,
)


class _DPGProxy:
    def __getattr__(self, name: str) -> Any:
        panel_module = importlib.import_module("src.gui.panels.btc_auto")
        return getattr(getattr(panel_module, "dpg"), name)


dpg = _DPGProxy()


class BTCAutoTPMixin:
    def _btca_tp_bind_subscriptions(self) -> None:
        if self._tp_subscriptions_bound:
            return
        self._bus.subscribe("CONTROL_STATUS", self._btca_tp_on_control_status)
        self._bus.subscribe("TP_ENGINE_STATUS", self._btca_tp_on_engine_status)
        self._bus.subscribe("TP_POSITIONS_UPDATED", self._btca_tp_on_positions_updated)
        self._bus.subscribe("TP_POSITION_TRIGGERED", self._btca_tp_on_position_triggered)
        self._bus.subscribe("TP_POSITION_CLOSE_RESULT", self._btca_tp_on_position_close_result)
        self._bus.subscribe("LOG_LINE", self._btca_tp_on_log_line)
        self._bus.subscribe("TP_EXCLUSIVE_OWNER", self._btca_tp_on_exclusive_owner)
        self._tp_subscriptions_bound = True

    def _btca_tp_sync_controls(self) -> None:
        proxy = self._tp_proxy
        if proxy is None:
            return
        self._btca_tp_apply_config_to_controls(proxy.get_take_profit_positions_config())

    def _btca_tp_apply_config_to_controls(self, config: dict[str, bool | float | int]) -> None:
        if dpg.does_item_exist("btca_tp_enabled"):
            dpg.set_value("btca_tp_enabled", bool(config["tp_pos_enabled"]))
        if dpg.does_item_exist("btca_tp_target_pct"):
            dpg.set_value("btca_tp_target_pct", float(config["tp_pos_target_pct"]))
        if dpg.does_item_exist("btca_tp_slippage_pct"):
            dpg.set_value("btca_tp_slippage_pct", float(config["tp_pos_slippage_pct"]))
        if dpg.does_item_exist("btca_tp_interval_sec"):
            dpg.set_value("btca_tp_interval_sec", int(config["tp_pos_scan_interval_sec"]))
        if dpg.does_item_exist("btca_tp_retry_max"):
            dpg.set_value("btca_tp_retry_max", int(config["tp_pos_retry_max"]))
        if dpg.does_item_exist("btca_tp_retry_backoff"):
            dpg.set_value("btca_tp_retry_backoff", float(config["tp_pos_retry_backoff_sec"]))

    def _btca_tp_on_apply(self, *_args: object) -> None:
        proxy = self._tp_proxy
        if proxy is None:
            self._btca_tp_append_log("Cannot apply TP config: control proxy unavailable.", level="warning")
            return
        config = proxy.apply_take_profit_positions_config(
            enabled=bool(dpg.get_value("btca_tp_enabled")),
            target_pct=float(dpg.get_value("btca_tp_target_pct")),
            slippage_pct=float(dpg.get_value("btca_tp_slippage_pct")),
            scan_interval_sec=int(dpg.get_value("btca_tp_interval_sec")),
            retry_max=int(dpg.get_value("btca_tp_retry_max")),
            retry_backoff_sec=float(dpg.get_value("btca_tp_retry_backoff")),
        )
        self._btca_tp_apply_config_to_controls(config)
        pushed = self._btca_tp_push_config_to_service(config)
        if pushed:
            self._btca_tp_append_log("Applied TP config and pushed to service.")
        else:
            self._btca_tp_append_log("Applied TP config locally.")

    def _btca_tp_on_start(self, *_args: object) -> None:
        if bool(settings.paper_mode):
            self._btca_tp_append_log("TP engine blocked: Paper Mode is ON.", level="warning")
            self._btca_tp_apply_mode_state()
            return
        self._btca_tp_on_apply()
        if self._btca_tp_set_service_enabled(True):
            self._btca_tp_append_log("TP engine start requested.")
            return
        self._btca_tp_append_log("TP engine unavailable: service is not ready.", level="warning")

    def _btca_tp_on_stop(self, *_args: object) -> None:
        if self._btca_tp_set_service_enabled(False):
            self._btca_tp_append_log("TP engine stop requested.")
            return
        self._btca_tp_append_log("TP engine unavailable: service is not ready.", level="warning")

    def _btca_tp_set_service_enabled(self, enabled: bool) -> bool:
        service = self._tp_service
        if service is None:
            return False

        for name in ("set_enabled", "set_scan_enabled"):
            method = getattr(service, name, None)
            if callable(method):
                try:
                    method(bool(enabled))
                    return True
                except Exception as exc:
                    self._btca_tp_append_log(f"TP service {name} failed: {exc}", level="warning")
                    return False

        method_names = ("start", "start_engine") if enabled else ("stop", "stop_engine", "shutdown")
        for name in method_names:
            method = getattr(service, name, None)
            if callable(method):
                try:
                    method()
                    return True
                except Exception as exc:
                    self._btca_tp_append_log(f"TP service {name} failed: {exc}", level="warning")
                    return False
        return False

    def _btca_tp_push_config_to_service(self, config: dict[str, bool | float | int]) -> bool:
        service = self._tp_service
        if service is None:
            return False

        payload: dict[str, Any] = {
            "enabled": bool(config["tp_pos_enabled"]),
            "target_pct": float(config["tp_pos_target_pct"]),
            "slippage_pct": float(config["tp_pos_slippage_pct"]),
            "scan_interval_sec": int(config["tp_pos_scan_interval_sec"]),
            "retry_max": int(config["tp_pos_retry_max"]),
            "retry_backoff_sec": float(config["tp_pos_retry_backoff_sec"]),
            "fast_scan_interval_ms": int(config.get("tp_pos_fast_scan_interval_ms", 250)),
            "degraded_alert_sec": float(config.get("tp_pos_degraded_alert_sec", 60.0)),
            "allow_stale_quote_close": bool(config.get("tp_pos_allow_stale_quote_close", True)),
        }
        for name in ("apply_config", "update_config", "set_config", "configure"):
            method = getattr(service, name, None)
            if not callable(method):
                continue
            try:
                method(payload)
                return True
            except TypeError:
                try:
                    method(**payload)
                    return True
                except Exception as exc:
                    self._btca_tp_append_log(f"TP service {name} failed: {exc}", level="warning")
                    return False
            except Exception as exc:
                self._btca_tp_append_log(f"TP service {name} failed: {exc}", level="warning")
                return False
        return False

    def _btca_tp_on_enabled_changed(self, _sender: Any, app_data: Any) -> None:
        owner = "btca" if bool(app_data) else None
        self._bus.publish("TP_EXCLUSIVE_OWNER", {"owner": owner})

    def _btca_tp_on_exclusive_owner(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        owner = str(data.get("owner") or "").strip().lower()
        self._btca_tp_set_locked(owner == "tp")

    def _btca_tp_set_locked(self, locked: bool) -> None:
        self._tp_locked = bool(locked)

        if dpg.does_item_exist("btca_tp_section_group"):
            if self._tp_locked and dpg.does_item_exist("tp_locked_overlay_theme"):
                dpg.bind_item_theme("btca_tp_section_group", "tp_locked_overlay_theme")
            else:
                dpg.bind_item_theme("btca_tp_section_group", 0)

        for tag in _BTCA_TP_INTERACTIVE_TAGS:
            if dpg.does_item_exist(tag):
                dpg.configure_item(tag, enabled=not self._tp_locked)

        notice = "BTCA TP locked: TP tab dang nam quyen dieu khien." if self._tp_locked else ""
        self._set_text_value("btca_tp_lock_notice", notice)
        self._btca_tp_apply_mode_state()

    def _btca_tp_on_engine_status(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        if not data:
            return
        if isinstance(data.get("running"), bool):
            self._tp_engine_state = "RUNNING" if bool(data.get("running")) else "STOPPED"
        else:
            state = data.get("state", data.get("status", self._tp_engine_state))
            self._tp_engine_state = str(state).upper()
        reason = data.get("reason")
        if reason is not None:
            self._tp_engine_reason = str(reason)
        pending_count = self._btca_tp_to_float(data.get("pending_count"), default=0.0)
        degraded_count = self._btca_tp_to_float(data.get("degraded_alert_count"), default=0.0)
        if pending_count and pending_count > 0:
            self._tp_engine_reason = f"{self._tp_engine_reason} | pending={int(pending_count)}"
        if degraded_count and degraded_count > 0:
            self._tp_engine_reason = f"{self._tp_engine_reason} | degraded={int(degraded_count)}"
        self._btca_tp_render_engine_status()
        self._btca_tp_apply_mode_state()

    def _btca_tp_on_positions_updated(self, payload: Any) -> None:
        rows: list[Any]
        if isinstance(payload, list):
            rows = cast(list[Any], payload)
        elif isinstance(payload, dict):
            payload_dict = cast(dict[str, Any], payload)
            candidate = payload_dict.get("positions", payload_dict.get("rows", []))
            if isinstance(candidate, list):
                rows = cast(list[Any], candidate)
            else:
                rows = []
        else:
            rows = []

        self._tp_positions = [
            normalized
            for item in rows
            for normalized in [self._btca_tp_normalize_position_row(item)]
            if normalized is not None
        ]
        valid_row_ids = {str(row.get("_row_id", "")) for row in self._tp_positions}
        self._tp_expanded_rows.intersection_update(valid_row_ids)
        self._btca_tp_render_positions()

    def _btca_tp_on_position_close_result(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        if not data:
            return
        success = bool(data.get("success"))
        market = str(data.get("market", data.get("market_id", "-")))
        action = str(data.get("action", data.get("last_action", "CLOSE")))
        error = str(data.get("error", data.get("last_error", ""))).strip()
        if success:
            self._btca_tp_append_log(f"{action} success for {market}.")
            self._btca_tp_settle_active_position(data)
            return
        if error:
            self._btca_tp_append_log(f"{action} failed for {market}: {error}", level="warning")
            return
        self._btca_tp_append_log(f"{action} failed for {market}.", level="warning")

    def _btca_tp_settle_active_position(self, close_data: dict[str, Any]) -> None:
        """Clear active_position in session_manager when TP closes a position early.

        Prevents infinite 'active position pending settlement' skips in _tick()
        for positions closed by the TP engine before market expiry.
        """
        session_manager = getattr(self, "_session_manager", None)
        if session_manager is None:
            return
        state = session_manager.get_state()
        active = state.active_position
        if not isinstance(active, dict):
            return

        # Match by market_id + outcome — both are present in the event and in active_position.
        event_market_id = str(close_data.get("market_id") or "").strip()
        event_outcome = str(close_data.get("outcome") or "").strip()
        active_market_id = str(active.get("market_id") or "").strip()
        active_outcome = str(active.get("outcome") or "").strip()
        if not event_market_id or event_market_id != active_market_id:
            return
        if event_outcome and event_outcome != active_outcome:
            return

        # Compute realized PnL: proceeds - cost.
        fill_price = self._btca_tp_to_float(close_data.get("fill_price"), default=None)
        fill_size = self._btca_tp_to_float(close_data.get("fill_size"), default=None)
        amount_usdc = self._btca_tp_to_float(active.get("amount_usdc"), default=0.0) or 0.0
        if fill_price is not None and fill_size is not None and fill_size > 0:
            pnl_usdc = fill_price * fill_size - amount_usdc
        else:
            pnl_usdc = 0.0

        stop_reason = session_manager.on_trade_result(pnl_usdc)
        session_manager.clear_active_position()

        emit = getattr(self, "_emit_runtime", None)
        if callable(emit):
            emit({"type": "TRADE_RESULT", "pnl_usdc": pnl_usdc, "stop_reason": stop_reason, "source": "tp_early_close"})
            if stop_reason:
                emit({"type": "STOPPED", "reason": stop_reason})

        signal_engine = getattr(self, "_signal_engine", None)
        if signal_engine is not None and callable(getattr(signal_engine, "on_trade_result", None)):
            position = self._btca_tp_to_float(active.get("entry_price"), default=None)
            outcome_dir = active_outcome
            signal_engine.on_trade_result(won=pnl_usdc >= 0.0, signal_direction=outcome_dir)

        self._btca_tp_append_log(
            f"Active position settled via TP early close: pnl={pnl_usdc:.4f} USDC"
            + (f" | stop: {stop_reason}" if stop_reason else "")
        )

    def _btca_tp_on_position_triggered(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        if not data:
            return
        market = str(data.get("market", data.get("market_id", "-")))
        pnl_pct = self._btca_tp_to_float(data.get("pnl_pct"), default=None)
        threshold_pct = self._btca_tp_to_float(data.get("threshold_pct"), default=None)
        threshold_source = str(data.get("threshold_source") or "global").strip().lower()
        threshold_suffix = " OVERRIDE" if threshold_source == "override" else ""
        self._btca_tp_append_log(
            f"TRIGGER {market}: pnl={self._btca_tp_format_percent(pnl_pct)} threshold={self._btca_tp_format_percent(threshold_pct)}{threshold_suffix}"
        )

    def _btca_tp_on_control_status(self, _payload: Any) -> None:
        self._btca_tp_apply_mode_state()

    def _btca_tp_on_log_line(self, payload: Any) -> None:
        data = self._payload_dict(payload)
        if not data:
            return
        scope = str(data.get("scope") or "").strip().lower()
        if scope != "take_profit_position":
            return
        level = str(data.get("level") or "info").lower()
        message = str(data.get("message") or "").strip()
        if not message:
            return
        self._btca_tp_append_log(message, level=level, timestamp=data.get("timestamp"))

    def _btca_tp_render_engine_status(self) -> None:
        self._set_text_value("btca_tp_engine_state", self._tp_engine_state)
        self._set_text_color("btca_tp_engine_state", self._status_color(self._tp_engine_state))
        self._set_text_value("btca_tp_engine_reason", self._tp_engine_reason)

    def _btca_tp_apply_mode_state(self) -> None:
        if self._tp_locked:
            for tag in _BTCA_TP_INTERACTIVE_TAGS:
                if dpg.does_item_exist(tag):
                    dpg.configure_item(tag, enabled=False)
            self._set_text_value("btca_tp_mode_notice", "BTCA TP panel is locked by TP tab ownership.")
            return

        service_ready = self._tp_service is not None
        paper_mode = bool(settings.paper_mode)
        engine_running = str(self._tp_engine_state).upper() == "RUNNING"

        hotreload_enabled = not paper_mode
        restart_required_enabled = (not paper_mode) and (not engine_running)

        for tag in ("btca_tp_enabled", "btca_tp_target_pct", "btca_tp_slippage_pct", "btca_tp_apply_btn"):
            if dpg.does_item_exist(tag):
                dpg.configure_item(tag, enabled=hotreload_enabled)

        for tag in ("btca_tp_interval_sec", "btca_tp_retry_max", "btca_tp_retry_backoff"):
            if dpg.does_item_exist(tag):
                dpg.configure_item(tag, enabled=restart_required_enabled)

        if dpg.does_item_exist("btca_tp_start_btn"):
            dpg.configure_item("btca_tp_start_btn", enabled=restart_required_enabled and service_ready)
        if dpg.does_item_exist("btca_tp_stop_btn"):
            dpg.configure_item("btca_tp_stop_btn", enabled=(not paper_mode) and engine_running and service_ready)

        notice = ""
        if paper_mode:
            notice = "TP engine is disabled while Paper Mode is ON."
        elif engine_running:
            notice = "TP engine is RUNNING. Interval/Retry/Backoff locked - stop engine to change."
        elif not service_ready:
            notice = "TP engine service is unavailable. Waiting for backend hook."
        self._set_text_value("btca_tp_mode_notice", notice)

    def _btca_tp_render_positions(self) -> None:
        if not dpg.does_item_exist("btca_tp_table"):
            return
        dpg.delete_item("btca_tp_table", children_only=True, slot=1)

        if not self._tp_positions:
            with dpg.table_row(parent="btca_tp_table"):
                dpg.add_text("No open positions")
                for _ in range(_BTCA_TP_TABLE_COLUMNS - 1):
                    dpg.add_text("")
            return

        for row in self._tp_positions:
            row_id = str(row.get("_row_id", ""))
            expanded = row_id in self._tp_expanded_rows
            expand_icon = "v" if expanded else ">"
            trigger = str(row["will_trigger"])
            trigger_color = (220, 220, 220)
            if trigger == "YES":
                trigger_color = (123, 237, 159)
            elif trigger == "STALE":
                trigger_color = (255, 214, 10)
            elif trigger == "NO":
                trigger_color = (160, 160, 160)

            pnl_abs_color = self._btca_tp_pnl_color(self._btca_tp_to_float(row.get("_pnl_abs_value"), default=None))
            pnl_pct_color = self._btca_tp_pnl_color(self._btca_tp_to_float(row.get("_pnl_pct_value"), default=None))
            threshold_color = _ERROR_TEXT_COLOR if bool(row.get("has_override")) else (220, 220, 220)

            with dpg.table_row(parent="btca_tp_table"):
                engine_running = str(self._tp_engine_state).upper() == "RUNNING"
                close_tag = f"btca_tp_close_{row_id}"
                with dpg.group(horizontal=True):
                    dpg.add_button(
                        label=f"{expand_icon}##btca_tp_expand_{row_id}",
                        width=22,
                        callback=self._btca_tp_on_toggle_detail,
                        user_data=row_id,
                    )
                    dpg.add_button(
                        label=f"X##btca_tp_close_{row_id}",
                        tag=close_tag,
                        width=22,
                        callback=self._btca_tp_on_manual_close,
                        user_data=row_id,
                        enabled=engine_running,
                    )
                    dpg.bind_item_theme(close_tag, "tp_btn_theme_red")
                dpg.add_text(self._truncate(str(row["market"]), 56))
                dpg.add_text(row["outcome"])
                dpg.add_text(row["qty"])
                dpg.add_text(row["avg_entry"])
                dpg.add_text(row["cost"])
                dpg.add_text(row["current"])
                dpg.add_text(row["quote_age"])
                dpg.add_text(row["pnl_abs"], color=pnl_abs_color)
                dpg.add_text(row["pnl_pct"], color=pnl_pct_color)
                dpg.add_text(row["threshold"], color=threshold_color)
                dpg.add_text(trigger, color=trigger_color)
                dpg.add_text(row["last_action"])

            if expanded:
                detail_line_1, detail_line_2, detail_line_3 = self._btca_tp_build_detail_lines(row)
                token_id = str(row.get("token_id") or row_id).strip()
                input_tag = f"btca_tp_override_input_{token_id}"
                dec_tag = f"btca_tp_override_dec_btn_{token_id}"
                inc_tag = f"btca_tp_override_inc_btn_{token_id}"
                set_tag = f"btca_tp_override_set_btn_{token_id}"
                clear_tag = f"btca_tp_override_clear_btn_{token_id}"
                with dpg.table_row(parent="btca_tp_table"):
                    dpg.add_text("")
                    with dpg.group(horizontal=False):
                        dpg.add_text(detail_line_1, color=_MATRIX_TEXT_COLOR)
                        dpg.add_text(detail_line_2, color=_MATRIX_TEXT_COLOR)
                        dpg.add_text(detail_line_3, color=_MATRIX_TEXT_COLOR)
                        with dpg.group(horizontal=True):
                            dpg.add_text("TP Override %", color=(255, 214, 10))
                            override_default = float(row.get("override_input_default") or 10.0)
                            if dpg.does_item_exist(input_tag):
                                dpg.set_value(input_tag, override_default)
                            else:
                                dpg.add_input_float(
                                    tag=input_tag,
                                    default_value=override_default,
                                    min_value=0.1,
                                    max_value=1000.0,
                                    min_clamped=True,
                                    max_clamped=True,
                                    width=88,
                                    step=0.0,
                                    format="%.2f",
                                )
                            dpg.bind_item_theme(input_tag, "tp_input_theme_dark")
                            dpg.add_spacer(width=2)
                            dpg.add_button(
                                label="+",
                                tag=inc_tag,
                                callback=self._btca_tp_on_adjust_row_tp_override,
                                user_data={"token_id": token_id, "input_tag": input_tag, "delta": 5.0},
                                width=28,
                            )
                            dpg.bind_item_theme(inc_tag, "tp_btn_theme_orange")
                            dpg.add_button(
                                label="-",
                                tag=dec_tag,
                                callback=self._btca_tp_on_adjust_row_tp_override,
                                user_data={"token_id": token_id, "input_tag": input_tag, "delta": -5.0},
                                width=28,
                            )
                            dpg.bind_item_theme(dec_tag, "tp_btn_theme_orange")
                            dpg.add_spacer(width=4)
                            dpg.add_button(
                                label="Set",
                                tag=set_tag,
                                callback=self._btca_tp_on_set_row_tp_override,
                                user_data={"token_id": token_id, "input_tag": input_tag},
                                width=56,
                            )
                            dpg.bind_item_theme(set_tag, "tp_btn_theme_orange")
                            dpg.add_button(
                                label="Clear",
                                tag=clear_tag,
                                callback=self._btca_tp_on_clear_row_tp_override,
                                user_data={"token_id": token_id, "input_tag": input_tag},
                                width=56,
                            )
                            dpg.bind_item_theme(clear_tag, "tp_btn_theme_orange")
                    for _ in range(_BTCA_TP_TABLE_COLUMNS - 2):
                        dpg.add_text("")

    def _btca_tp_render_logs(self) -> None:
        if not dpg.does_item_exist("btca_tp_log_container"):
            return
        dpg.delete_item("btca_tp_log_container", children_only=True)
        for text, color in self._tp_logs:
            dpg.add_text(text, parent="btca_tp_log_container", color=color, wrap=0)
        dpg.set_y_scroll("btca_tp_log_container", -1.0)

    def _btca_tp_append_log(self, message: str, *, level: str = "info", timestamp: Any = None) -> None:
        ts_value = timestamp if timestamp is not None else datetime.now(timezone.utc)
        ts_text = self._format_timestamp(ts_value)
        level_key = str(level or "info").lower()
        level_text = level_key.upper()
        color = _BTCA_TP_LOG_COLORS.get(level_key, _BTCA_TP_LOG_COLORS["info"])
        self._tp_logs.append((f"{ts_text} [{level_text}] {message}", color))
        self._btca_tp_render_logs()

    def _btca_tp_on_toggle_detail(self, _sender: Any, _app_data: Any, user_data: Any) -> None:
        row_id = str(user_data or "").strip()
        if not row_id:
            return
        if row_id in self._tp_expanded_rows:
            self._tp_expanded_rows.remove(row_id)
        else:
            self._tp_expanded_rows.add(row_id)
        self._btca_tp_render_positions()

    def _btca_tp_on_manual_close(self, _sender: Any, _app_data: Any, user_data: Any) -> None:
        row_id = str(user_data or "").strip()
        if not row_id:
            return
        service = self._tp_service
        if service is None:
            self._btca_tp_append_log(f"Cannot close {row_id}: TP service unavailable.", level="warning")
            return
        trigger_method = getattr(service, "trigger_close", None)
        if not callable(trigger_method):
            self._btca_tp_append_log("Manual close not supported by current service.", level="warning")
            return
        token_id = next(
            (str(r.get("token_id") or "") for r in self._tp_positions if str(r.get("_row_id", "")) == row_id),
            row_id,
        )
        if not token_id:
            self._btca_tp_append_log(f"Cannot close row {row_id}: no token_id available.", level="warning")
            return
        queued = trigger_method(token_id)
        if queued:
            self._btca_tp_append_log(f"Manual close queued for {token_id}.")
        else:
            self._btca_tp_append_log(f"Cannot close {token_id}: position not found in service.", level="warning")

    def _btca_tp_on_adjust_row_tp_override(self, _sender: Any, _app_data: Any, user_data: Any) -> None:
        data = self._payload_dict(user_data)
        token_id = str(data.get("token_id") or "").strip()
        input_tag = str(data.get("input_tag") or "").strip()
        delta = self._btca_tp_to_float(data.get("delta"), default=0.0) or 0.0
        if not token_id:
            self._btca_tp_append_log("Cannot adjust TP override: token_id missing.", level="warning")
            return
        if not input_tag or (not dpg.does_item_exist(input_tag)):
            self._btca_tp_append_log(f"Cannot adjust TP override for {token_id}: input field unavailable.", level="warning")
            return

        current_value = self._btca_tp_normalize_override_value(dpg.get_value(input_tag))
        if current_value is None:
            global_default = 10.0
            if self._tp_proxy is not None:
                global_default = self._btca_tp_to_float(
                    self._tp_proxy.get_take_profit_positions_config().get("tp_pos_target_pct"),
                    default=10.0,
                ) or 10.0
            current_value = float(global_default)
        next_value = self._btca_tp_normalize_override_value(current_value + delta)
        if next_value is None:
            return
        dpg.set_value(input_tag, next_value)
        self._btca_tp_on_set_row_tp_override(_sender, _app_data, {"token_id": token_id, "input_tag": input_tag})

    def _btca_tp_on_set_row_tp_override(self, _sender: Any, _app_data: Any, user_data: Any) -> None:
        data = self._payload_dict(user_data)
        token_id = str(data.get("token_id") or "").strip()
        input_tag = str(data.get("input_tag") or "").strip()
        if not token_id:
            self._btca_tp_append_log("Cannot set TP override: token_id missing.", level="warning")
            return
        if not input_tag or (not dpg.does_item_exist(input_tag)):
            self._btca_tp_append_log(f"Cannot set TP override for {token_id}: input field unavailable.", level="warning")
            return

        raw_value = dpg.get_value(input_tag)
        normalized_value = self._btca_tp_normalize_override_value(raw_value)
        if normalized_value is None:
            self._btca_tp_append_log(
                f"Invalid TP override input for token={token_id}. Please enter a numeric value.",
                level="warning",
            )
            return
        dpg.set_value(input_tag, normalized_value)

        service = self._tp_service
        if service is None:
            self._btca_tp_append_log(f"TP override service unavailable for token={token_id}.", level="warning")
            return

        set_method = getattr(service, "set_target_pct_override", None)
        if not callable(set_method):
            self._btca_tp_append_log("TP override is not supported by current service.", level="warning")
            return

        try:
            set_method(token_id, normalized_value)
        except Exception as exc:
            self._btca_tp_append_log(f"Failed to set TP override for token={token_id}: {exc}", level="warning")
            return

        self._btca_tp_append_log(f"Set TP override token={token_id} target={normalized_value:.2f}%")

    def _btca_tp_on_clear_row_tp_override(self, _sender: Any, _app_data: Any, user_data: Any) -> None:
        data = self._payload_dict(user_data)
        token_id = str(data.get("token_id") or "").strip()
        input_tag = str(data.get("input_tag") or "").strip()
        if not token_id:
            self._btca_tp_append_log("Cannot clear TP override: token_id missing.", level="warning")
            return

        service = self._tp_service
        if service is None:
            self._btca_tp_append_log(f"TP override service unavailable for token={token_id}.", level="warning")
            return

        clear_method = getattr(service, "clear_target_pct_override", None)
        if not callable(clear_method):
            self._btca_tp_append_log("TP override is not supported by current service.", level="warning")
            return

        try:
            removed = bool(clear_method(token_id))
        except Exception as exc:
            self._btca_tp_append_log(f"Failed to clear TP override for token={token_id}: {exc}", level="warning")
            return

        if input_tag and dpg.does_item_exist(input_tag):
            default_threshold = 10.0
            if self._tp_proxy is not None:
                default_threshold = self._btca_tp_to_float(
                    self._tp_proxy.get_take_profit_positions_config().get("tp_pos_target_pct"),
                    default=10.0,
                ) or 10.0
            dpg.set_value(input_tag, float(default_threshold))

        if removed:
            self._btca_tp_append_log(f"Cleared TP override for token={token_id}")
        else:
            self._btca_tp_append_log(f"No TP override found for token={token_id}", level="warning")

    def _btca_tp_normalize_position_row(self, payload: Any) -> dict[str, Any] | None:
        if hasattr(payload, "model_dump"):
            try:
                payload = payload.model_dump()  # type: ignore[call-arg]
            except Exception:
                return None
        if not isinstance(payload, dict):
            return None

        data = cast(dict[str, Any], payload)
        target = self._btca_tp_to_float(data.get("threshold_pct"), default=float(settings.tp_pos_target_pct))
        base_threshold_pct = self._btca_tp_to_float(data.get("base_threshold_pct"), default=float(settings.tp_pos_target_pct))
        override_threshold_pct = self._btca_tp_to_float(data.get("override_threshold_pct"), default=None)
        threshold_source = str(data.get("threshold_source") or "global").strip().lower()
        has_override = bool(data.get("has_override")) or (threshold_source == "override")
        quote_age = self._btca_tp_to_float(data.get("quote_age_sec", data.get("quote_age")), default=None)
        pnl_pct = self._btca_tp_to_float(data.get("pnl_pct"), default=None)
        will_trigger = data.get("will_trigger")
        stale = bool(data.get("is_stale")) or (quote_age is not None and quote_age > 10.0)
        trigger_text = self._btca_tp_normalize_trigger_text(will_trigger, pnl_pct=pnl_pct, target=target, stale=stale)
        pnl_abs = self._btca_tp_to_float(data.get("pnl_abs_usdc", data.get("pnl_usdc")), default=None)

        token_id = self._btca_tp_to_text(data.get("token_id"), "")
        threshold_text = self._btca_tp_format_percent(target)
        if has_override:
            threshold_text = f"{threshold_text} OVERRIDE"

        return {
            "_row_id": token_id
            or self._btca_tp_to_text(data.get("market", data.get("market_id")), "-")
            + ":"
            + self._btca_tp_to_text(data.get("outcome", data.get("side")), "-"),
            "token_id": token_id,
            "market": self._btca_tp_to_text(data.get("market", data.get("market_id", data.get("question"))), "-"),
            "outcome": self._btca_tp_to_text(data.get("outcome", data.get("side")), "-"),
            "qty": self._btca_tp_format_number(data.get("qty", data.get("net_qty", data.get("size"))), 4),
            "avg_entry": self._btca_tp_format_number(
                data.get("avg_entry", data.get("avg_entry_price", data.get("entry_price"))),
                4,
            ),
            "cost": self._btca_tp_format_number(data.get("cost_usdc", data.get("cost")), 2),
            "current": self._btca_tp_format_number(data.get("current_usdc", data.get("current")), 2),
            "quote_age": self._btca_tp_format_number(quote_age, 1),
            "pnl_abs": self._btca_tp_format_number(pnl_abs, 2),
            "pnl_pct": self._btca_tp_format_percent(pnl_pct),
            "_pnl_abs_value": pnl_abs,
            "_pnl_pct_value": pnl_pct,
            "threshold": threshold_text,
            "threshold_source": threshold_source,
            "has_override": has_override,
            "override_input_default": override_threshold_pct if override_threshold_pct is not None else base_threshold_pct,
            "will_trigger": trigger_text,
            "last_action": self._btca_tp_to_text(data.get("last_action", data.get("action")), "-"),
            "last_error": self._btca_tp_to_text(data.get("last_error", data.get("error")), ""),
            "updated_at": self._format_timestamp(data.get("updated_at", data.get("timestamp"))),
        }

    @staticmethod
    def _btca_tp_to_text(value: Any, default: str) -> str:
        text = str(value).strip() if value is not None else ""
        return text if text else default

    @staticmethod
    def _btca_tp_to_float(value: Any, *, default: float | None) -> float | None:
        if value is None:
            return default
        try:
            return float(value)
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _btca_tp_format_number(value: Any, precision: int) -> str:
        if value is None:
            return "-"
        try:
            return f"{float(value):.{precision}f}"
        except (TypeError, ValueError):
            return "-"

    @staticmethod
    def _btca_tp_format_percent(value: Any) -> str:
        if value is None:
            return "-"
        try:
            return f"{float(value):.2f}%"
        except (TypeError, ValueError):
            return "-"

    @staticmethod
    def _btca_tp_build_detail_lines(row: dict[str, Any]) -> tuple[str, str, str]:
        market_raw = str(row.get("market", "-")).strip() or "-"
        market_name, series_name = BTCAutoTPMixin._btca_tp_split_market_series(market_raw)
        last_error = str(row.get("last_error", "")).strip() or "-"
        updated_at = str(row.get("updated_at", "-")).strip() or "-"
        return (
            f"Market: {market_name}",
            f"Series: {series_name}",
            f"Last Error: {last_error} | Updated: {updated_at}",
        )

    @staticmethod
    def _btca_tp_split_market_series(market: str) -> tuple[str, str]:
        text = str(market or "").strip()
        if not text:
            return "-", "-"
        if " - " not in text:
            return text, "-"
        market_name, series_name = text.rsplit(" - ", 1)
        normalized_market = market_name.strip() or text
        normalized_series = series_name.strip() or "-"
        return normalized_market, normalized_series

    @staticmethod
    def _btca_tp_normalize_override_value(value: Any) -> float | None:
        try:
            parsed = float(value)
        except (TypeError, ValueError):
            return None
        return max(0.1, min(parsed, 1000.0))

    @staticmethod
    def _btca_tp_pnl_color(value: float | None) -> tuple[int, int, int]:
        if value is None:
            return (220, 220, 220)
        if value > 0:
            return (123, 237, 159)
        if value < 0:
            return (255, 107, 107)
        return (220, 220, 220)

    @staticmethod
    def _btca_tp_normalize_trigger_text(value: Any, *, pnl_pct: float | None, target: float | None, stale: bool) -> str:
        if stale:
            return "STALE"
        if isinstance(value, bool):
            return "YES" if value else "NO"
        text = str(value or "").strip().upper()
        if text in {"YES", "NO", "STALE"}:
            return text
        if pnl_pct is None or target is None:
            return "NO"
        return "YES" if pnl_pct >= target else "NO"
