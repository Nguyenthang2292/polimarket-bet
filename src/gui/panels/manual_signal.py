from __future__ import annotations

from typing import Any, TYPE_CHECKING, cast

import dearpygui.dearpygui as _dpg

from src.gui.event_bus import AppEventBus
from src.gui.panels.base import BasePanel

if TYPE_CHECKING:
    from src.gui.models.control_proxy import ControlProxy

dpg: Any = _dpg

_SOURCES: tuple[tuple[str, str, float], ...] = (
    ("grok", "Grok", 0.60),
    ("gemini", "Gemini Search", 0.20),
    ("serp", "SerpAPI + Gemini", 0.20),
)
_SOURCE_CARD_HEIGHT = 170
_SOURCE_STATUS_NEUTRAL = (170, 170, 170)
_SOURCE_STATUS_OK = (123, 237, 159)
_SOURCE_STATUS_ERROR = (247, 37, 133)
_SOURCE_CARD_THEME_NEUTRAL = "ms_source_card_theme_neutral"
_SOURCE_CARD_THEME_OK = "ms_source_card_theme_ok"
_SOURCE_CARD_THEME_ERROR = "ms_source_card_theme_error"
_RESULT_BOX_THEME = "ms_result_box_theme"
_SOURCE_CARD_BG = (34, 36, 43, 255)
_SOURCE_CARD_BORDER_NEUTRAL = (76, 82, 96, 255)
_SOURCE_CARD_BORDER_OK = (63, 196, 137, 255)
_SOURCE_CARD_BORDER_ERROR = (220, 72, 118, 255)
_RESULT_BOX_BG = (52, 52, 58, 255)
_RESULT_BOX_BORDER = (76, 82, 96, 255)
_ICHING_BOX_HEIGHT = 220
_RISK_BOX_HEIGHT = 84


class ManualSignalPanel(BasePanel):
    def __init__(self, bus: AppEventBus, runner: Any, proxy: "ControlProxy | None" = None) -> None:
        super().__init__(bus, tag="panel_manual_signal")
        self._runner = runner
        self._proxy = proxy
        self._subscriptions_bound = False
        self._live_session: dict[str, Any] | None = None

    def build(self, visible: bool = True) -> None:
        self._ensure_source_card_themes()
        self._ensure_result_box_theme()
        self._ensure_button_theme()
        with dpg.child_window(tag=self._tag, show=visible, border=False):
            dpg.add_text("MANUAL SIGNAL", color=(123, 237, 159))
            dpg.add_separator()
            dpg.add_spacer(height=6)
            dpg.add_text("Enter match in format: Team A vs Team B / League")
            with dpg.group(horizontal=True):
                dpg.add_input_text(
                    tag="ms_match_input",
                    width=560,
                    default_value="",
                    hint="Zhejiang Zhiye FC vs Chongqing Tonglianglong / CSL",
                )
                dpg.add_button(label="Analyze", tag="ms_analyze_btn", callback=self._on_analyze, width=140)
                dpg.bind_item_theme("ms_analyze_btn", "ms_btn_theme_orange")
            dpg.add_text("", tag="ms_status_text", color=(160, 160, 160))

            self._build_take_profit_section()

            dpg.add_spacer(height=10)
            dpg.add_separator()
            dpg.add_text("Weighted research sources", color=(255, 214, 10))
            with dpg.table(
                header_row=False,
                policy=dpg.mvTable_SizingStretchProp,
                borders_innerV=False,
                borders_outerH=False,
                borders_outerV=False,
                borders_innerH=False,
                row_background=False,
                width=-1,
            ):
                dpg.add_table_column(init_width_or_weight=1.0)
                dpg.add_table_column(init_width_or_weight=0.08)
                dpg.add_table_column(init_width_or_weight=1.0)
                dpg.add_table_column(init_width_or_weight=0.08)
                dpg.add_table_column(init_width_or_weight=1.0)
                with dpg.table_row():
                    for idx, (source, label, weight) in enumerate(_SOURCES):
                        with dpg.table_cell():
                            with dpg.child_window(
                                tag=f"ms_{source}_card",
                                border=True,
                                height=_SOURCE_CARD_HEIGHT,
                                no_scrollbar=True,
                            ):
                                dpg.add_text(f"{label} ({weight:.0%})", color=(76, 201, 240))
                                dpg.add_spacer(height=4)
                                dpg.add_separator()
                                dpg.add_spacer(height=8)
                                dpg.add_text("Winner: --", tag=f"ms_{source}_winner")
                                dpg.add_spacer(height=2)
                                dpg.add_text("Confidence: --", tag=f"ms_{source}_conf")
                                dpg.add_spacer(height=2)
                                dpg.add_text(
                                    "Status: --",
                                    tag=f"ms_{source}_status",
                                    color=_SOURCE_STATUS_NEUTRAL,
                                    wrap=260,
                                )
                            dpg.bind_item_theme(f"ms_{source}_card", _SOURCE_CARD_THEME_NEUTRAL)
                        if idx < len(_SOURCES) - 1:
                            with dpg.table_cell():
                                dpg.add_spacer(width=8)

            dpg.add_separator()
            dpg.add_text("I-Ching confirmation", color=(255, 214, 10))
            dpg.add_text("Verdict: --", tag="ms_iching_verdict")
            with dpg.child_window(tag="ms_iching_interp_box", border=True, width=-1, height=_ICHING_BOX_HEIGHT):
                dpg.add_text("", tag="ms_iching_interp", wrap=400)
            dpg.bind_item_theme("ms_iching_interp_box", _RESULT_BOX_THEME)

            dpg.add_separator()
            dpg.add_text("Position sizing", color=(255, 214, 10))
            dpg.add_text("Balance: --", tag="ms_balance")
            dpg.add_text("Base stake: --", tag="ms_base_stake")
            dpg.add_text("Strategy: --", tag="ms_mg_strategy")
            dpg.add_text("Step: --", tag="ms_mg_step")
            dpg.add_text("Stake: --", tag="ms_mg_stake")
            with dpg.child_window(tag="ms_risk_warning_box", border=True, width=-1, height=_RISK_BOX_HEIGHT):
                dpg.add_text("", tag="ms_risk_warning", wrap=-1)
            dpg.bind_item_theme("ms_risk_warning_box", _RESULT_BOX_THEME)
            dpg.add_separator()
            dpg.add_text("CONCLUSION: --", tag="ms_conclusion", color=(123, 237, 159), wrap=-1)

        self._bind_subscriptions()
        self._reset_display()

    def _ensure_source_card_themes(self) -> None:
        if not dpg.does_item_exist(_SOURCE_CARD_THEME_NEUTRAL):
            with dpg.theme(tag=_SOURCE_CARD_THEME_NEUTRAL):
                with dpg.theme_component(dpg.mvChildWindow):
                    dpg.add_theme_color(dpg.mvThemeCol_ChildBg, _SOURCE_CARD_BG)
                    dpg.add_theme_color(dpg.mvThemeCol_Border, _SOURCE_CARD_BORDER_NEUTRAL)
        if not dpg.does_item_exist(_SOURCE_CARD_THEME_OK):
            with dpg.theme(tag=_SOURCE_CARD_THEME_OK):
                with dpg.theme_component(dpg.mvChildWindow):
                    dpg.add_theme_color(dpg.mvThemeCol_ChildBg, _SOURCE_CARD_BG)
                    dpg.add_theme_color(dpg.mvThemeCol_Border, _SOURCE_CARD_BORDER_OK)
        if not dpg.does_item_exist(_SOURCE_CARD_THEME_ERROR):
            with dpg.theme(tag=_SOURCE_CARD_THEME_ERROR):
                with dpg.theme_component(dpg.mvChildWindow):
                    dpg.add_theme_color(dpg.mvThemeCol_ChildBg, _SOURCE_CARD_BG)
                    dpg.add_theme_color(dpg.mvThemeCol_Border, _SOURCE_CARD_BORDER_ERROR)

    def _ensure_result_box_theme(self) -> None:
        if dpg.does_item_exist(_RESULT_BOX_THEME):
            return
        with dpg.theme(tag=_RESULT_BOX_THEME):
            with dpg.theme_component(dpg.mvChildWindow):
                dpg.add_theme_color(dpg.mvThemeCol_ChildBg, _RESULT_BOX_BG)
                dpg.add_theme_color(dpg.mvThemeCol_Border, _RESULT_BOX_BORDER)
                dpg.add_theme_style(dpg.mvStyleVar_WindowPadding, 10, 8)
                dpg.add_theme_style(dpg.mvStyleVar_ItemSpacing, 8, 4)

    def _ensure_button_theme(self) -> None:
        if dpg.does_item_exist("ms_btn_theme_orange"):
            return
        with dpg.theme(tag="ms_btn_theme_orange"):
            with dpg.theme_component(dpg.mvButton):
                dpg.add_theme_color(dpg.mvThemeCol_Button, (255, 140, 0, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (255, 165, 0, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (200, 100, 0, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Text, (18, 18, 18, 255))
                dpg.add_theme_color(dpg.mvThemeCol_TextDisabled, (70, 70, 70, 255))

    def _build_take_profit_section(self) -> None:
        dpg.add_separator()
        dpg.add_text("Take Profit", color=(123, 237, 159))

        with dpg.group(horizontal=True):
            dpg.add_checkbox(
                label="Enable",
                tag="ms_tp_enabled_toggle",
                default_value=False,
                callback=self._on_tp_enabled_toggle,
            )
            dpg.add_spacer(width=16)
            dpg.add_text("Target %:")
            dpg.add_input_float(
                tag="ms_tp_target_pct_input",
                default_value=10.0,
                min_value=0.1,
                max_value=1000.0,
                min_clamped=True,
                max_clamped=True,
                width=90,
                step=0.5,
                callback=self._on_tp_target_pct_changed,
            )

        dpg.add_spacer(height=4)
        with dpg.group(horizontal=True):
            dpg.add_text("Baseline (USDC):")
            dpg.add_spacer(width=6)
            dpg.add_text("-", tag="ms_tp_baseline_display")
            dpg.add_spacer(width=20)
            dpg.add_text("Session PnL%:")
            dpg.add_spacer(width=6)
            dpg.add_text("-", tag="ms_tp_pnl_display")

    @staticmethod
    def _source_card_theme_by_error(error: Any) -> str:
        if error:
            return _SOURCE_CARD_THEME_ERROR
        return _SOURCE_CARD_THEME_OK

    def _bind_subscriptions(self) -> None:
        if self._subscriptions_bound:
            return
        self._bus.subscribe("MANUAL_SIGNAL_STARTED", self._on_started)
        self._bus.subscribe("MANUAL_SIGNAL_SOURCE_DONE", self._on_source_done)
        self._bus.subscribe("MANUAL_SIGNAL_PREDICTION", self._on_prediction)
        self._bus.subscribe("MANUAL_SIGNAL_ICHING", self._on_iching)
        self._bus.subscribe("MANUAL_SIGNAL_SIZING", self._on_sizing)
        self._bus.subscribe("MANUAL_SIGNAL_COMPLETE", self._on_complete)
        self._bus.subscribe("MANUAL_SIGNAL_ERROR", self._on_error)
        self._bus.subscribe("DATA_UPDATED", self._on_data_updated)
        self._subscriptions_bound = True

    def _on_analyze(self, _sender: Any, _app_data: Any) -> None:
        raw_input = str(dpg.get_value("ms_match_input") or "").strip()
        if not raw_input:
            self._set_text_value("ms_status_text", "Please enter a match")
            return
        self._reset_display()
        self._set_text_value("ms_status_text", "Analyzing...")
        dpg.configure_item("ms_analyze_btn", enabled=False)
        try:
            self._runner.run_in_thread(raw_input)
        except Exception as exc:
            self._set_text_value("ms_status_text", f"Error: {exc}")
            dpg.configure_item("ms_analyze_btn", enabled=True)

    def _on_started(self, payload: dict[str, Any] | None) -> None:
        data = self._payload_dict(payload)
        match_raw = str(data.get("match_raw") or "")
        self._set_text_value("ms_status_text", f"Analyzing: {match_raw}")
        dpg.configure_item("ms_analyze_btn", enabled=False)

    def _on_source_done(self, payload: dict[str, Any] | None) -> None:
        data = self._payload_dict(payload)
        source = str(data.get("source") or "").lower()
        winner = data.get("winner") or "--"
        confidence = data.get("confidence")
        error = data.get("error")
        if source not in {"grok", "gemini", "serp"}:
            return
        self._set_text_value(f"ms_{source}_winner", f"Winner: {winner}")
        if isinstance(confidence, float):
            conf_text = f"{confidence:.0%}"
        else:
            conf_text = "--"
        self._set_text_value(f"ms_{source}_conf", f"Confidence: {conf_text}")
        status_text = f"ERROR: {error}" if error else "OK"
        self._set_text_value(f"ms_{source}_status", status_text)
        self._set_text_color(
            f"ms_{source}_status",
            _SOURCE_STATUS_ERROR if error else _SOURCE_STATUS_OK,
        )
        card_tag = f"ms_{source}_card"
        if dpg.does_item_exist(card_tag):
            dpg.bind_item_theme(card_tag, self._source_card_theme_by_error(error))

    def _on_prediction(self, payload: dict[str, Any] | None) -> None:
        data = self._payload_dict(payload)
        team = data.get("recommended_team", "--")
        score = data.get("weighted_score", 0.0)
        agreement = data.get("sources_agreement", "--")
        if isinstance(score, float):
            score_text = f"{score:.0%}"
        else:
            score_text = "--"
        self._set_text_value("ms_conclusion", f"Prediction: {team} ({score_text}) | {agreement}")

    def _refresh_iching_interp_wrap(self) -> None:
        if not dpg.does_item_exist("ms_iching_interp"):
            return

        wrap_width = 400
        if dpg.does_item_exist("ms_iching_interp_box"):
            try:
                rect_size = dpg.get_item_rect_size("ms_iching_interp_box")
                if isinstance(rect_size, (list, tuple)) and rect_size:
                    width = int(rect_size[0])
                    if width > 40:
                        wrap_width = max(180, width - 24)
            except Exception:
                pass

        dpg.configure_item("ms_iching_interp", wrap=wrap_width)

    def _on_iching(self, payload: dict[str, Any] | None) -> None:
        data = self._payload_dict(payload)
        verdict = str(data.get("verdict") or "--").upper()
        interpretation = str(data.get("interpretation") or "")
        color = (123, 237, 159) if verdict == "YES" else (247, 37, 133)
        self._set_text_value("ms_iching_verdict", f"Verdict: {verdict}")
        self._set_text_color("ms_iching_verdict", color)
        self._refresh_iching_interp_wrap()
        self._set_text_value("ms_iching_interp", interpretation)

    def _on_sizing(self, payload: dict[str, Any] | None) -> None:
        data = self._payload_dict(payload)
        balance = float(data.get("balance_usdc") or 0.0)
        base = float(data.get("base_stake") or 0.0)
        strategy = str(data.get("martingale_strategy") or "--")
        step = int(data.get("martingale_step") or 0)
        martingale = float(data.get("martingale_stake") or 0.0)
        warning = str(data.get("risk_warning") or "")
        if warning.upper() == "NONE":
            warning = ""

        self._set_text_value("ms_balance", f"Balance: {balance:.2f} USDC")
        self._set_text_value("ms_base_stake", f"Base stake: {base:.2f} USDC")
        self._set_text_value("ms_mg_strategy", f"Strategy: {strategy}")
        self._set_text_value("ms_mg_step", f"Step: {step}")
        self._set_text_value("ms_mg_stake", f"Stake: {martingale:.2f} USDC")
        self._set_text_value("ms_risk_warning", warning)

    def _on_data_updated(self, payload: dict[str, Any] | None) -> None:
        data = self._payload_dict(payload)
        if not data:
            return

        session = self._extract_session_payload(data)
        if session is not None:
            self._live_session = self._merge_session_payload(session)

        account_balance = data.get("account_balance")
        if isinstance(account_balance, dict):
            account_balance_dict = cast(dict[str, Any], account_balance)
            merged = dict(self._live_session) if isinstance(self._live_session, dict) else {}
            merged.update(account_balance_dict)
            self._live_session = merged

        self._refresh_take_profit_state()

    def _on_tp_enabled_toggle(self, _sender: Any, app_data: Any) -> None:
        if self._proxy is None:
            return
        self._proxy.set_take_profit_enabled(bool(app_data))
        self._refresh_take_profit_state()

    def _on_tp_target_pct_changed(self, _sender: Any, app_data: Any) -> None:
        if self._proxy is None:
            return
        self._proxy.set_take_profit_pct(float(app_data))
        self._refresh_take_profit_state()

    def _refresh_take_profit_state(self) -> None:
        if self._proxy is None:
            state: dict[str, float | bool | None] = {"enabled": False, "target_pct": 10.0, "baseline": None}
        else:
            state = self._proxy.get_take_profit_state()

        enabled = bool(state.get("enabled", False))

        target_pct_raw = state.get("target_pct", 10.0)
        try:
            target_pct = float(target_pct_raw) if target_pct_raw is not None else 10.0
        except (TypeError, ValueError):
            target_pct = 10.0

        baseline_raw = state.get("baseline")
        try:
            baseline = float(baseline_raw) if baseline_raw is not None else None
        except (TypeError, ValueError):
            baseline = None

        if dpg.does_item_exist("ms_tp_enabled_toggle"):
            dpg.set_value("ms_tp_enabled_toggle", enabled)
            dpg.configure_item("ms_tp_enabled_toggle", enabled=self._proxy is not None)
        if dpg.does_item_exist("ms_tp_target_pct_input"):
            dpg.set_value("ms_tp_target_pct_input", target_pct)
            dpg.configure_item("ms_tp_target_pct_input", enabled=self._proxy is not None)

        baseline_text = f"{baseline:.2f}" if baseline is not None else "-"
        if dpg.does_item_exist("ms_tp_baseline_display"):
            dpg.set_value("ms_tp_baseline_display", baseline_text)

        current_balance = None
        if isinstance(self._live_session, dict):
            current_balance = self._first_float(
                self._live_session,
                "account_balance",
                "clob_balance",
                "current_bankroll",
                "bankroll",
            )
        pnl_text = "-"
        if baseline is not None and baseline > 0 and current_balance is not None:
            pnl_pct = ((current_balance - baseline) / baseline) * 100.0
            pnl_text = f"{pnl_pct:+.2f}%"
        if dpg.does_item_exist("ms_tp_pnl_display"):
            dpg.set_value("ms_tp_pnl_display", pnl_text)

    def _merge_session_payload(self, incoming: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(self._live_session, dict):
            return dict(incoming)
        merged = dict(self._live_session)
        for key, value in incoming.items():
            if value is not None:
                merged[key] = value
        return merged

    @staticmethod
    def _extract_session_payload(data: dict[str, Any]) -> dict[str, Any] | None:
        for key in ("session", "session_info", "active_session", "live_session", "martingale_session"):
            value = data.get(key)
            if isinstance(value, dict):
                return cast(dict[str, Any], value)
        if any(key in data for key in ("starting_bankroll", "current_bankroll", "bankroll", "total_trades", "wins", "losses", "total_pnl")):
            return data
        return None

    @staticmethod
    def _first_float(data: dict[str, Any], *keys: str) -> float | None:
        for key in keys:
            if key in data and data[key] is not None:
                try:
                    return float(data[key])
                except Exception:
                    continue
        return None

    def _on_complete(self, payload: dict[str, Any] | None) -> None:
        data = self._payload_dict(payload)
        team = data.get("recommended_team", "--")
        score = data.get("weighted_score", 0.0)
        verdict = data.get("iching_verdict", "--")
        base = float(data.get("base_stake") or 0.0)
        martingale = float(data.get("martingale_stake") or 0.0)
        if isinstance(score, float):
            score_text = f"{score:.0%}"
        else:
            score_text = "--"
        self._set_text_value(
            "ms_conclusion",
            f"CONCLUSION: {team} ({score_text}) | I-Ching: {verdict} | Base: {base:.2f} USDC | Martingale: {martingale:.2f} USDC",
        )
        self._set_text_value("ms_status_text", "Analysis complete")
        dpg.configure_item("ms_analyze_btn", enabled=True)

    def _on_error(self, payload: dict[str, Any] | None) -> None:
        data = self._payload_dict(payload)
        stage = str(data.get("stage") or "?")
        error = str(data.get("error") or "Unknown error")
        self._set_text_value("ms_status_text", f"ERROR [{stage}]: {error}")
        dpg.configure_item("ms_analyze_btn", enabled=True)

    def _reset_display(self) -> None:
        for source, _, _ in _SOURCES:
            self._set_text_value(f"ms_{source}_winner", "Winner: --")
            self._set_text_value(f"ms_{source}_conf", "Confidence: --")
            self._set_text_value(f"ms_{source}_status", "Status: --")
            self._set_text_color(f"ms_{source}_status", _SOURCE_STATUS_NEUTRAL)
            card_tag = f"ms_{source}_card"
            if dpg.does_item_exist(card_tag):
                dpg.bind_item_theme(card_tag, _SOURCE_CARD_THEME_NEUTRAL)
        self._set_text_value("ms_iching_verdict", "Verdict: --")
        self._set_text_color("ms_iching_verdict", (220, 220, 220))
        self._set_text_value("ms_iching_interp", "")
        self._set_text_value("ms_balance", "Balance: --")
        self._set_text_value("ms_base_stake", "Base stake: --")
        self._set_text_value("ms_mg_strategy", "Strategy: --")
        self._set_text_value("ms_mg_step", "Step: --")
        self._set_text_value("ms_mg_stake", "Stake: --")
        self._set_text_value("ms_risk_warning", "")
        self._set_text_value("ms_conclusion", "CONCLUSION: --")
        self._refresh_take_profit_state()
