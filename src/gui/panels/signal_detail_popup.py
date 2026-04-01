from __future__ import annotations

from typing import Any
import webbrowser

import dearpygui.dearpygui as dpg

_WINDOW_TAG = "signal_detail_popup_window"


class SignalDetailPopup:
    """Modal popup for displaying details of one live signal row."""

    def show(self, signal: dict[str, Any]) -> None:
        if dpg.does_item_exist(_WINDOW_TAG):
            dpg.delete_item(_WINDOW_TAG)

        market_id = str(signal.get("market_id") or "-")
        phase = str(signal.get("phase") or "-")
        action = str(signal.get("action") or "-")
        side = str(signal.get("side") or "-")
        profile = str(signal.get("profile") or "-")
        stake = self._coerce_float(signal.get("stake_usdc"))
        confidence = self._coerce_float(signal.get("confidence_score"))
        agreement = self._coerce_float(signal.get("agreement_ratio"))
        source_quality = self._coerce_float(signal.get("source_quality"))
        reasons = signal.get("reasons")
        reasons_lines = reasons if isinstance(reasons, list) else [str(reasons or "-")]
        summary = str(signal.get("summary") or signal.get("summary_short") or "-")

        iching_verdict = str(signal.get("iching_verdict") or "-").upper()
        iching_nhat_than = str(signal.get("iching_nhat_than") or "-")
        iching_nguyet_lenh = str(signal.get("iching_nguyet_lenh") or "-")
        iching_the_vi_tri = signal.get("iching_the_vi_tri")
        iching_ung_vi_tri = signal.get("iching_ung_vi_tri")
        iching_dong_haos = signal.get("iching_dong_haos")
        if not isinstance(iching_dong_haos, list):
            iching_dong_haos = []

        order_id = str(signal.get("order_id") or "-")
        error_message = str(signal.get("error_message") or "-")

        with dpg.window(
            label=f"Signal Detail - {market_id}",
            modal=True,
            tag=_WINDOW_TAG,
            width=820,
            height=620,
            no_resize=False,
            no_move=False,
        ):
            with dpg.group(horizontal=True):
                dpg.add_button(label="Close", width=90, callback=self._on_close_clicked)
                dpg.add_button(label="Open Polymarket", width=150, callback=self._on_open_polymarket)

            dpg.add_separator()
            dpg.add_text(f"Phase: {phase} | Action: {action} | Side: {side}")
            dpg.add_text(
                "Confidence: {confidence} | Agreement: {agreement} | Source Q: {source_quality}".format(
                    confidence=self._format_ratio(confidence),
                    agreement=self._format_ratio(agreement),
                    source_quality=self._format_ratio(source_quality),
                )
            )
            dpg.add_text(f"Profile: {profile} | Stake: {self._format_money(stake)}")
            dpg.add_spacer(height=8)

            dpg.add_text("Summary")
            dpg.add_text(summary, wrap=760)
            dpg.add_spacer(height=8)

            dpg.add_text("Reasons")
            dpg.add_input_text(
                default_value="\n".join(str(line) for line in reasons_lines if str(line).strip()),
                multiline=True,
                readonly=True,
                width=-1,
                height=150,
            )
            dpg.add_spacer(height=8)

            dpg.add_text("I-Ching")
            dpg.add_text(f"Verdict: {iching_verdict}")
            dpg.add_text(f"Nhat Than: {iching_nhat_than} | Nguyet Lenh: {iching_nguyet_lenh}")
            dpg.add_text(
                f"The: {self._format_hao(iching_the_vi_tri)} | Ung: {self._format_hao(iching_ung_vi_tri)} | Hao dong: {self._format_dong_haos(iching_dong_haos)}"
            )
            dpg.add_spacer(height=8)

            dpg.add_text("Order")
            dpg.add_text(f"Order ID: {order_id}")
            dpg.add_text(f"Error: {error_message}", wrap=760)

    def _on_close_clicked(self, *_args: Any) -> None:
        if dpg.does_item_exist(_WINDOW_TAG):
            dpg.delete_item(_WINDOW_TAG)

    @staticmethod
    def _on_open_polymarket(*_args: Any) -> None:
        webbrowser.open("https://polymarket.com/orders")

    @staticmethod
    def _coerce_float(value: Any) -> float | None:
        if value is None:
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _format_ratio(value: float | None) -> str:
        if value is None:
            return "-"
        return f"{value:.2f}"

    @staticmethod
    def _format_money(value: float | None) -> str:
        if value is None:
            return "-"
        return f"${value:,.2f}"

    @staticmethod
    def _format_hao(value: Any) -> str:
        if value is None:
            return "-"
        return f"Hao {value}"

    @staticmethod
    def _format_dong_haos(values: list[Any]) -> str:
        if not values:
            return "-"
        return ", ".join(str(item) for item in values)
