from __future__ import annotations

import boto3
from pydantic import BaseModel
import structlog

logger = structlog.get_logger()


class SQSPublisher:
    def __init__(self, queue_url: str, client=None):
        self.queue_url = queue_url
        self.client = client or boto3.client("sqs")

    def publish(self, event: BaseModel) -> str:
        body = event.model_dump_json()
        response = self.client.send_message(
            QueueUrl=self.queue_url,
            MessageBody=body,
        )
        message_id = response["MessageId"]
        logger.info(
            "sqs.published",
            queue=self.queue_url,
            message_id=message_id,
            event_type=type(event).__name__,
        )
        return message_id


class SQSConsumer:
    def __init__(self, queue_url: str, client=None, max_messages: int = 10, wait_seconds: int = 20):
        self.queue_url = queue_url
        self.client = client or boto3.client("sqs")
        self.max_messages = max_messages
        self.wait_seconds = wait_seconds

    def receive(self) -> list[dict]:
        response = self.client.receive_message(
            QueueUrl=self.queue_url,
            MaxNumberOfMessages=self.max_messages,
            WaitTimeSeconds=self.wait_seconds,
        )
        return response.get("Messages", [])

    def delete(self, receipt_handle: str) -> None:
        self.client.delete_message(
            QueueUrl=self.queue_url,
            ReceiptHandle=receipt_handle,
        )
