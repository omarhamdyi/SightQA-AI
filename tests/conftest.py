"""Pytest fixtures for SightQA API, auth, and service tests."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from sightqa.api.deps import get_event_publisher, get_redis_store
from sightqa.api.main import app
from sightqa.api.routers.auth import get_user_repository
from sightqa.api.routers.jobs import get_job_service
from sightqa.db.models import Base
from sightqa.db.session import get_db
from sightqa.infra.rabbitmq import InMemoryPublisher
from sightqa.infra.redis_client import InMemoryRedisStore
from sightqa.repositories.job_repository import JobRepository
from sightqa.repositories.user_repository import UserRepository
from sightqa.services.job_service import JobService


@pytest.fixture()
def db_session() -> Iterator[Session]:
    """Provide an isolated in-memory SQLite database session per test."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = TestingSession()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


@pytest.fixture()
def redis_store() -> InMemoryRedisStore:
    """Provide an isolated in-memory Redis store per test."""
    return InMemoryRedisStore()


@pytest.fixture()
def event_publisher() -> InMemoryPublisher:
    """Provide an isolated in-memory RabbitMQ publisher per test."""
    return InMemoryPublisher()


@pytest.fixture()
def anon_client(
    db_session: Session,
    redis_store: InMemoryRedisStore,
    event_publisher: InMemoryPublisher,
    tmp_path: Path,
) -> Iterator[TestClient]:
    """Unauthenticated FastAPI TestClient wired to the isolated DB, Redis, and RabbitMQ."""
    upload_dir = tmp_path / "uploads"

    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_redis_store] = lambda: redis_store
    app.dependency_overrides[get_event_publisher] = lambda: event_publisher
    app.dependency_overrides[get_job_service] = lambda: JobService(
        repository=JobRepository(db_session), upload_dir=upload_dir
    )
    app.dependency_overrides[get_user_repository] = lambda: UserRepository(db_session)

    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture()
def client(anon_client: TestClient) -> TestClient:
    """Authenticated TestClient pre-loaded with a registered user's Bearer JWT token."""
    res = anon_client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Omar Hamdy",
            "email": "omar@sightqa.ai",
            "password": "securepassword123",
        },
    )
    assert res.status_code == 201
    token = res.json()["access_token"]
    anon_client.headers["Authorization"] = f"Bearer {token}"
    return anon_client
