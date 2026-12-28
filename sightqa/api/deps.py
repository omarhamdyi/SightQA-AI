"""FastAPI dependency providers for Redis and RabbitMQ infrastructure."""

from __future__ import annotations

from functools import lru_cache

from sightqa.core.config import settings
from sightqa.infra.rabbitmq import EventPublisher, RabbitMQBroker
from sightqa.infra.redis_client import InMemoryRedisStore, RedisStore


@lru_cache(maxsize=1)
def get_redis_store() -> RedisStore | InMemoryRedisStore:
    """Return a singleton RedisStore configured from `settings.redis_url`."""
    return RedisStore(settings.redis_url)


@lru_cache(maxsize=1)
def get_event_publisher() -> EventPublisher:
    """Return a singleton RabbitMQBroker configured from `settings.rabbitmq_url`."""
    return RabbitMQBroker(settings.rabbitmq_url)
