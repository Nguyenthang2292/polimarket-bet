from __future__ import annotations

from typing import Any

import dearpygui.dearpygui as dpg

from src.gui.event_bus import AppEventBus
from src.gui.panels.base import BasePanel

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
_SOURCE_CARD_BG = (34, 36, 43, 255)
_SOURCE_CARD_BORDER_NEUTRAL = (76, 82, 96, 255)
_SOURCE_CARD_BORDER_OK = (63, 196, 137, 255)
_SOURCE_CARD_BORDER_ERROR = (220, 72, 118, 255)


class ManualSignalPanel(BasePanel):
    def __init__(self, bus: AppEventBus, runner: Any) -> None:
        super().__init__(bus, tag="panel_manual_signal")
        self._runner = runner
        self._subscriptions_bound = False

    def build(self, visible: bool = True) -> None:
        self._ensure_source_card_themes()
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
            dpg.add_text("", tag="ms_status_text", color=(160, 160, 160))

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
            dpg.add_input_text(
                tag="ms_iching_interp",
                multiline=True,
                readonly=True,
                width=-1,
                height=90,
                default_value="",
            )

            dpg.add_separator()
            dpg.add_text("Position sizing", color=(255, 214, 10))
            dpg.add_text("Balance: --", tag="ms_balance")
            dpg.add_text("Base stake: --", tag="ms_base_stake")
            dpg.add_text("Strategy: --", tag="ms_mg_strategy")
            dpg.add_text("Step: --", tag="ms_mg_step")
            dpg.add_text("Stake: --", tag="ms_mg_stake")
            dpg.add_input_text(
                tag="ms_risk_warning",
                multiline=True,
                readonly=True,
                width=-1,
                height=50,
                default_value="",
            )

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

    def _on_iching(self, payload: dict[str, Any] | None) -> None:
        data = self._payload_dict(payload)
        verdict = str(data.get("verdict") or "--").upper()
        interpretation = str(data.get("interpretation") or "")
        color = (123, 237, 159) if verdict == "YES" else (247, 37, 133)
        self._set_text_value("ms_iching_verdict", f"Verdict: {verdict}")
        self._set_text_color("ms_iching_verdict", color)
        self._set_text_value("ms_iching_interp", interpretation[:1200])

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
