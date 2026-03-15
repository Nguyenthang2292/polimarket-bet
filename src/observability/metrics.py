from __future__ import annotations

from datetime import datetime, timezone

import boto3
import structlog


logger = structlog.get_logger()


class MetricsPublisher:
    def __init__(self, namespace: str = "PolymarketBot", client=None):
        self.namespace = namespace
        self.client = client or boto3.client("cloudwatch")

    def _put(
        self,
        metric_name: str,
        value: float = 1.0,
        unit: str = "Count",
        dimensions: list | None = None,
    ) -> None:
        self.client.put_metric_data(
            Namespace=self.namespace,
            MetricData=[
                {
                    "MetricName": metric_name,
                    "Value": value,
                    "Unit": unit,
                    "Timestamp": datetime.now(timezone.utc),
                    "Dimensions": dimensions or [],
                }
            ],
        )

    def record_decision(self, action: str) -> None:
        self._put("DecisionCount", dimensions=[{"Name": "Action", "Value": action}])

    def record_grok_error(self) -> None:
        self._put("GrokError")

    def record_order_fill(self, success: bool) -> None:
        self._put("OrderFill", dimensions=[{"Name": "Success", "Value": str(success)}])

    def record_daily_pnl(self, pnl_usdc: float) -> None:
        self._put("DailyPnL", value=pnl_usdc, unit="None")
