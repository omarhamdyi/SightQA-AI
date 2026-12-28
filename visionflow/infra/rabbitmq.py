"""RabbitMQ durable queues, DLQ wiring, and in-memory publisher for tests."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from typing import Any, Protocol

import pika

logger = logging.getLogger("rabbitmq")

VIDEO_JOBS_QUEUE = "video_jobs"
NOTIFICATIONS_QUEUE = "notifications"
DLX_NAME = "sightqa.dlx"


class EventPublisher(Protocol):
    """Abstraction for publishing async video jobs and notification events."""

    def publish_video_job(self, payload: dict[str, Any]) -> None: ...

    def publish_notification(self, payload: dict[str, Any]) -> None: ...


class InMemoryPublisher:
    """In-memory EventPublisher used in automated tests and offline fallback."""

    def __init__(self) -> None:
        self.video_jobs: list[dict[str, Any]] = []
        self.notifications: list[dict[str, Any]] = []

    def publish_video_job(self, payload: dict[str, Any]) -> None:
        self.video_jobs.append(dict(payload))

    def publish_notification(self, payload: dict[str, Any]) -> None:
        self.notifications.append(dict(payload))


class RabbitMQBroker:
    """Durable RabbitMQ producer/consumer with DLX and manual ACKs."""

    def __init__(self, url: str) -> None:
        self._url = url

    def _connect(self) -> pika.BlockingConnection:
        params = pika.URLParameters(self._url)
        return pika.BlockingConnection(params)

    @staticmethod
    def declare_topology(channel: pika.adapters.blocking_connection.BlockingChannel) -> None:
        """Declare durable DLX, DLQs, and primary queues (`video_jobs`, `notifications`)."""
        channel.exchange_declare(exchange=DLX_NAME, exchange_type="direct", durable=True)
        for queue_name in (VIDEO_JOBS_QUEUE, NOTIFICATIONS_QUEUE):
            dlq_name = f"{queue_name}.dlq"
            channel.queue_declare(queue=dlq_name, durable=True)
            channel.queue_bind(queue=dlq_name, exchange=DLX_NAME, routing_key=queue_name)
            channel.queue_declare(
                queue=queue_name,
                durable=True,
                arguments={
                    "x-dead-letter-exchange": DLX_NAME,
                    "x-dead-letter-routing-key": queue_name,
                },
            )

    def _publish(self, queue_name: str, payload: dict[str, Any]) -> None:
        conn = self._connect()
        try:
            ch = conn.channel()
            self.declare_topology(ch)
            ch.basic_publish(
                exchange="",
                routing_key=queue_name,
                body=json.dumps(payload).encode("utf-8"),
                properties=pika.BasicProperties(
                    delivery_mode=2,
                    content_type="application/json",
                ),
            )
        finally:
            conn.close()

    def publish_video_job(self, payload: dict[str, Any]) -> None:
        """Publish a persistent `.mp4` clip analysis job to `video_jobs`."""
        self._publish(VIDEO_JOBS_QUEUE, payload)

    def publish_notification(self, payload: dict[str, Any]) -> None:
        """Publish a persistent escalation alert event to `notifications`."""
        self._publish(NOTIFICATIONS_QUEUE, payload)

    def consume(
        self,
        queue_name: str,
        handler: Callable[[dict[str, Any]], None],
        *,
        prefetch_count: int = 1,
    ) -> None:
        """Consume messages from `queue_name` with manual ACKs and DLQ nacking."""
        conn = self._connect()
        ch = conn.channel()
        self.declare_topology(ch)
        ch.basic_qos(prefetch_count=prefetch_count)

        def _on_message(
            channel: pika.adapters.blocking_connection.BlockingChannel,
            method: pika.spec.Basic.Deliver,
            _properties: pika.spec.BasicProperties,
            body: bytes,
        ) -> None:
            try:
                payload = json.loads(body.decode("utf-8"))
                handler(payload)
                channel.basic_ack(delivery_tag=method.delivery_tag)
            except Exception as exc:
                logger.exception("Message handling failed on queue=%s: %s", queue_name, exc)
                channel.basic_nack(delivery_tag=method.delivery_tag, requeue=False)

        ch.basic_consume(queue=queue_name, on_message_callback=_on_message, auto_ack=False)
        logger.info("Listening on RabbitMQ queue=%s (prefetch=%s)", queue_name, prefetch_count)
        ch.start_consuming()
