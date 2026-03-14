from datetime import datetime
import json
from unittest.mock import MagicMock

import pytest
from botocore.exceptions import ClientError

from src.events.schemas import MarketCandidateEvent
from src.messaging.sqs import SQSConsumer, SQSPublisher


@pytest.fixture
def mock_sqs_client() -> MagicMock:
    client = MagicMock()
    client.send_message.return_value = {"MessageId": "msg-001"}
    return client


def test_publisher_sends_json(mock_sqs_client: MagicMock) -> None:
    publisher = SQSPublisher(client=mock_sqs_client, queue_url="https://sqs/test")
    event = MarketCandidateEvent(
        market_id="m1",
        condition_id="c1",
        token_yes="0xY",
        token_no="0xN",
        sport="nba",
        spread=0.01,
        liquidity=1000.0,
        volume=500.0,
        resolve_time=datetime(2026, 5, 1),
        implied_prob_yes=0.7,
    )
    publisher.publish(event)
    mock_sqs_client.send_message.assert_called_once()
    call_kwargs = mock_sqs_client.send_message.call_args[1]
    body = json.loads(call_kwargs["MessageBody"])
    assert body["market_id"] == "m1"


def test_publisher_raises_on_client_error(mock_sqs_client: MagicMock) -> None:
    mock_sqs_client.send_message.side_effect = ClientError(
        {"Error": {"Code": "QueueDoesNotExist", "Message": "Queue not found"}},
        "SendMessage",
    )
    publisher = SQSPublisher(client=mock_sqs_client, queue_url="https://sqs/bad")
    event = MarketCandidateEvent(
        market_id="m1",
        condition_id="c1",
        token_yes="0xY",
        token_no="0xN",
        sport="nba",
        spread=0.01,
        liquidity=1000.0,
        volume=500.0,
        resolve_time=datetime(2026, 5, 1),
        implied_prob_yes=0.7,
    )
    with pytest.raises(ClientError):
        publisher.publish(event)
