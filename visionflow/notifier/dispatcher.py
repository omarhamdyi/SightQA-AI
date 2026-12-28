"""Async Notification Dispatcher consuming `notifications` queue for Webhook & Telegram alerts."""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any

import httpx

from visionflow.core.config import settings
from visionflow.core.logging import setup_logging
from visionflow.infra.rabbitmq import NOTIFICATIONS_QUEUE, RabbitMQBroker

logger = logging.getLogger("notifier")


class NotificationDispatcher:
    """Delivers confirmed SightQA violation alerts to Webhook and Telegram channels."""

    def __init__(
        self,
        *,
        http_client: httpx.Client | None = None,
        telegram_bot_token: str = "",
        telegram_chat_id: str = "",
        webhook_url: str = "",
    ) -> None:
        self._client = http_client or httpx.Client(timeout=10.0)
        self._telegram_bot_token = telegram_bot_token.strip()
        self._telegram_chat_id = telegram_chat_id.strip()
        self._webhook_url = webhook_url.strip()

    def deliver(self, event: dict[str, Any]) -> dict[str, bool]:
        """Deliver an escalation event to configured Webhook and/or Telegram targets."""
        results: dict[str, bool] = {"webhook": False, "telegram": False}
        camera_name = event.get("camera_name", f"Camera #{event.get('camera_id')}")
        branch_name = event.get("branch_name", "Unknown Branch")
        label = event.get("label", "Bare Hand")
        confidence = float(event.get("confidence", 0.0))
        staff_note = event.get("staff_note") or "None"

        summary = (
            f"SightQA Alert: {label} detected in {camera_name} ({branch_name})\n"
            f"Confidence: {confidence:.0%} | QA Note: {staff_note}"
        )

        if self._webhook_url:
            resp = self._client.post(
                self._webhook_url,
                json={**event, "message": summary},
            )
            resp.raise_for_status()
            results["webhook"] = True

        if self._telegram_bot_token and self._telegram_chat_id:
            snapshot_path = Path(str(event.get("snapshot_path", "")))
            base_url = f"https://api.telegram.org/bot{self._telegram_bot_token}"
            if snapshot_path.is_file():
                with snapshot_path.open("rb") as photo_file:
                    resp = self._client.post(
                        f"{base_url}/sendPhoto",
                        data={"chat_id": self._telegram_chat_id, "caption": summary},
                        files={"photo": (snapshot_path.name, photo_file, "image/jpeg")},
                    )
            else:
                resp = self._client.post(
                    f"{base_url}/sendMessage",
                    json={"chat_id": self._telegram_chat_id, "text": summary},
                )
            resp.raise_for_status()
            results["telegram"] = True

        return results


def main() -> None:
    """Run RabbitMQ consumer on `notifications` queue with manual ACKs and DLQ."""
    setup_logging()
    dispatcher = NotificationDispatcher(
        telegram_bot_token=settings.telegram_bot_token,
        telegram_chat_id=settings.telegram_chat_id,
        webhook_url=settings.alert_webhook_url,
    )
    broker = RabbitMQBroker(settings.rabbitmq_url)
    backoff = 2
    while True:
        try:
            broker.consume(NOTIFICATIONS_QUEUE, dispatcher.deliver, prefetch_count=4)
        except Exception as exc:
            logger.warning("Notifier RabbitMQ consumer error (%s); retrying in %ss", exc, backoff)
            time.sleep(backoff)
            backoff = min(backoff * 2, 60)


if __name__ == "__main__":
    main()
