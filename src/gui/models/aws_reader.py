from __future__ import annotations

from datetime import datetime, timedelta, timezone
from importlib import import_module
from typing import Any, Protocol, TypedDict, cast

import structlog

boto3: Any = import_module("boto3")
logger = structlog.get_logger()


METRIC_NAMES: list[str] = ["DecisionCount", "GrokError", "OrderFill", "DailyPnL"]


class _SQSAttributes(TypedDict):
    ApproximateNumberOfMessages: str


class _SQSGetQueueAttributesResponse(TypedDict):
    Attributes: _SQSAttributes


class _SQSClient(Protocol):
    def get_queue_attributes(
        self,
        *,
        QueueUrl: str,
        AttributeNames: list[str],
    ) -> _SQSGetQueueAttributesResponse: ...


class _ECSListTasksResponse(TypedDict, total=False):
    taskArns: list[str]


class _ECSTask(TypedDict, total=False):
    group: str
    lastStatus: str


class _ECSDescribeTasksResponse(TypedDict, total=False):
    tasks: list[_ECSTask]


class _ECSClient(Protocol):
    def list_tasks(self, *, cluster: str) -> _ECSListTasksResponse: ...

    def describe_tasks(
        self,
        *,
        cluster: str,
        tasks: list[str],
    ) -> _ECSDescribeTasksResponse: ...


class _CloudWatchDatapoint(TypedDict, total=False):
    Sum: float


class _CloudWatchMetricStatisticsResponse(TypedDict, total=False):
    Datapoints: list[_CloudWatchDatapoint]


class _CloudWatchClient(Protocol):
    def get_metric_statistics(
        self,
        *,
        Namespace: str,
        MetricName: str,
        StartTime: datetime,
        EndTime: datetime,
        Period: int,
        Statistics: list[str],
    ) -> _CloudWatchMetricStatisticsResponse: ...


class AWSReader:
    def __init__(
        self,
        queue_urls: dict[str, str],
        ecs_cluster: str = "",
        region: str = "ap-southeast-1",
    ) -> None:
        self._queue_urls = queue_urls
        self._cluster = ecs_cluster
        self._sqs: _SQSClient = cast(_SQSClient, boto3.client("sqs", region_name=region))
        self._ecs: _ECSClient = cast(_ECSClient, boto3.client("ecs", region_name=region))
        self._cw: _CloudWatchClient = cast(
            _CloudWatchClient, boto3.client("cloudwatch", region_name=region)
        )

    def get_queue_depths(self) -> dict[str, int]:
        result: dict[str, int] = {}
        for name, url in self._queue_urls.items():
            try:
                response = self._sqs.get_queue_attributes(
                    QueueUrl=url,
                    AttributeNames=["ApproximateNumberOfMessages"],
                )
                result[name] = int(response["Attributes"]["ApproximateNumberOfMessages"])
            except Exception as exc:
                logger.warning(
                    "aws_reader.sqs_get_queue_attributes_error",
                    queue_name=name,
                    queue_url=url,
                    error_type=type(exc).__name__,
                    error=str(exc),
                )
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
        except Exception as exc:
            logger.warning(
                "aws_reader.ecs_tasks_error",
                cluster=self._cluster,
                error_type=type(exc).__name__,
                error=str(exc),
            )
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
                result[metric] = points[0].get("Sum") if points else None
            except Exception as exc:
                logger.warning(
                    "aws_reader.cloudwatch_metric_error",
                    metric_name=metric,
                    error_type=type(exc).__name__,
                    error=str(exc),
                )
                result[metric] = None

        return result
