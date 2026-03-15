from unittest.mock import MagicMock

from src.gui.models.aws_reader import AWSReader


def _make_reader(sqs=None, ecs=None, cw=None):
    reader = AWSReader(
        queue_urls={
            "market_candidates": "https://sqs.test/q1",
            "enriched_signals": "https://sqs.test/q2",
            "trade_decisions": "https://sqs.test/q3",
            "execution_results": "https://sqs.test/q4",
        },
        ecs_cluster="test-cluster",
    )
    if sqs:
        reader._sqs = sqs
    if ecs:
        reader._ecs = ecs
    if cw:
        reader._cw = cw
    return reader


def test_get_queue_depths() -> None:
    sqs = MagicMock()
    sqs.get_queue_attributes.return_value = {
        "Attributes": {"ApproximateNumberOfMessages": "7"}
    }
    reader = _make_reader(sqs=sqs)
    depths = reader.get_queue_depths()
    assert depths["market_candidates"] == 7
    assert len(depths) == 4


def test_get_queue_depths_handles_error() -> None:
    sqs = MagicMock()
    sqs.get_queue_attributes.side_effect = Exception("no creds")
    reader = _make_reader(sqs=sqs)
    depths = reader.get_queue_depths()
    assert all(value == -1 for value in depths.values())


def test_get_ecs_tasks() -> None:
    ecs = MagicMock()
    ecs.list_tasks.return_value = {"taskArns": ["arn:1", "arn:2"]}
    ecs.describe_tasks.return_value = {
        "tasks": [
            {"taskArn": "arn:1", "group": "service:ingestion-worker", "lastStatus": "RUNNING"},
            {"taskArn": "arn:2", "group": "service:enrichment-worker", "lastStatus": "PENDING"},
        ]
    }
    reader = _make_reader(ecs=ecs)
    tasks = reader.get_ecs_tasks()
    assert len(tasks) == 2
    assert tasks[0]["name"] == "ingestion-worker"
    assert tasks[0]["status"] == "RUNNING"


def test_get_ecs_tasks_handles_error() -> None:
    ecs = MagicMock()
    ecs.list_tasks.side_effect = Exception("no creds")
    reader = _make_reader(ecs=ecs)
    assert reader.get_ecs_tasks() == []


def test_get_cloudwatch_metrics() -> None:
    cw = MagicMock()
    cw.get_metric_statistics.return_value = {
        "Datapoints": [{"Sum": 42.0, "Timestamp": "2026-03-15T00:00:00Z"}]
    }
    reader = _make_reader(cw=cw)
    metrics = reader.get_cloudwatch_metrics()
    assert metrics["DecisionCount"] == 42.0


def test_get_cloudwatch_metrics_no_datapoints() -> None:
    cw = MagicMock()
    cw.get_metric_statistics.return_value = {"Datapoints": []}
    reader = _make_reader(cw=cw)
    metrics = reader.get_cloudwatch_metrics()
    assert metrics["DecisionCount"] is None