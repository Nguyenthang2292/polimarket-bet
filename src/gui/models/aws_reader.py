from __future__ import annotations

from datetime import datetime, timedelta, timezone

import boto3


METRIC_NAMES = ["DecisionCount", "GrokError", "OrderFill", "DailyPnL"]


class AWSReader:
    def __init__(
        self,
        queue_urls: dict[str, str],
        ecs_cluster: str = "",
        region: str = "ap-southeast-1",
    ) -> None:
        self._queue_urls = queue_urls
        self._cluster = ecs_cluster
        self._sqs = boto3.client("sqs", region_name=region)
        self._ecs = boto3.client("ecs", region_name=region)
        self._cw = boto3.client("cloudwatch", region_name=region)

    def get_queue_depths(self) -> dict[str, int]:
        result: dict[str, int] = {}
        for name, url in self._queue_urls.items():
            try:
                response = self._sqs.get_queue_attributes(
                    QueueUrl=url,
                    AttributeNames=["ApproximateNumberOfMessages"],
                )
                result[name] = int(response["Attributes"]["ApproximateNumberOfMessages"])
            except Exception:
                result[name] = -1
        return result

    def get_ecs_tasks(self) -> list[dict[str, str]]:
        try:
            arns = self._ecs.list_tasks(cluster=self._cluster).get("taskArns", [])
            if not arns:
                return []

            tasks = self._ecs.describe_tasks(cluster=self._cluster, tasks=arns).get("tasks", [])
            return [
                {
                    "name": task.get("group", "unknown").split(":")[-1],
                    "status": task.get("lastStatus", "UNKNOWN"),
                }
                for task in tasks
            ]
        except Exception:
            return []

    def get_cloudwatch_metrics(self) -> dict[str, float | None]:
        result: dict[str, float | None] = {}
        now = datetime.now(timezone.utc)

        for metric in METRIC_NAMES:
            try:
                response = self._cw.get_metric_statistics(
                    Namespace="PolymarketBot",
                    MetricName=metric,
                    StartTime=now - timedelta(hours=1),
                    EndTime=now,
                    Period=3600,
                    Statistics=["Sum"],
                )
                points = response.get("Datapoints", [])
                result[metric] = points[0]["Sum"] if points else None
            except Exception:
                result[metric] = None

        return result