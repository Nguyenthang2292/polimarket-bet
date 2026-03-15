from __future__ import annotations

import dearpygui.dearpygui as dpg

from src.gui.event_bus import AppEventBus
from src.gui.panels.base import BasePanel

QUEUE_NAMES = [
    "market_candidates",
    "enriched_signals",
    "trade_decisions",
    "execution_results",
]
METRIC_NAMES = ["DecisionCount", "GrokError", "OrderFill", "DailyPnL"]


class AWSPanel(BasePanel):
    def __init__(self, bus: AppEventBus) -> None:
        super().__init__(bus, tag="panel_aws")

    def build(self, visible: bool = True) -> None:
        with dpg.child_window(tag=self._tag, show=visible, border=False):
            dpg.add_text("AWS PANEL", color=(76, 201, 240))
            dpg.add_separator()
            dpg.add_spacer(height=8)

            dpg.add_text("SQS Queue Depths", color=(76, 201, 240))
            for name in QUEUE_NAMES:
                with dpg.group(horizontal=True):
                    dpg.add_text(f"{name}:")
                    dpg.add_text("-", tag=f"sqs_{name}")

            dpg.add_spacer(height=12)

            dpg.add_text("ECS Tasks", color=(76, 201, 240))
            dpg.add_text("-", tag="ecs_tasks_text")

            dpg.add_spacer(height=12)

            dpg.add_text("CloudWatch Metrics (last 1h)", color=(76, 201, 240))
            for metric in METRIC_NAMES:
                with dpg.group(horizontal=True):
                    dpg.add_text(f"{metric}:")
                    dpg.add_text("-", tag=f"cw_{metric}")

        self._bus.subscribe("AWS_STATUS", self._on_aws_status)

    def _on_aws_status(self, payload: dict) -> None:
        depths = payload.get("depths", {})
        for name in QUEUE_NAMES:
            value = depths.get(name, -1)
            text = str(value) if value >= 0 else "ERR"
            color = (247, 37, 133) if value < 0 else (255, 214, 10) if value > 10 else (123, 237, 159)
            dpg.set_value(f"sqs_{name}", text)
            dpg.configure_item(f"sqs_{name}", color=color)

        tasks = payload.get("tasks", [])
        if tasks:
            lines = "\n".join(f"  {task['name']}: {task['status']}" for task in tasks)
        else:
            lines = "  No tasks found"
        dpg.set_value("ecs_tasks_text", lines)

        metrics = payload.get("metrics", {})
        for metric in METRIC_NAMES:
            value = metrics.get(metric)
            dpg.set_value(f"cw_{metric}", f"{value:.2f}" if value is not None else "-")