from unittest.mock import MagicMock

from src.observability.metrics import MetricsPublisher


def test_publish_decision_throughput() -> None:
    mock_cw = MagicMock()
    publisher = MetricsPublisher(client=mock_cw, namespace="PolymarketBot/Test")
    publisher.record_decision(action="ENTER")
    mock_cw.put_metric_data.assert_called_once()
    call_args = mock_cw.put_metric_data.call_args[1]
    assert call_args["Namespace"] == "PolymarketBot/Test"
    metric_data = call_args["MetricData"][0]
    assert metric_data["MetricName"] == "DecisionCount"
    assert metric_data["Dimensions"][0]["Value"] == "ENTER"


def test_publish_grok_error_rate() -> None:
    mock_cw = MagicMock()
    publisher = MetricsPublisher(client=mock_cw, namespace="PolymarketBot/Test")
    publisher.record_grok_error()
    mock_cw.put_metric_data.assert_called_once()
    metric_data = mock_cw.put_metric_data.call_args[1]["MetricData"][0]
    assert metric_data["MetricName"] == "GrokError"
