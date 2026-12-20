"""Pytest fixtures for VisionFlow API and service tests."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from visionflow.api.main import app
from visionflow.api.routers.jobs import get_job_service
from visionflow.db.models import Base
from visionflow.repositories.job_repository import JobRepository
from visionflow.services.job_service import JobService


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
def client(db_session: Session, tmp_path: Path) -> Iterator[TestClient]:
    """Provide a FastAPI TestClient wired to the isolated DB and temp upload folder."""
    upload_dir = tmp_path / "uploads"

    def _override_service() -> JobService:
        return JobService(repository=JobRepository(db_session), upload_dir=upload_dir)

    app.dependency_overrides[get_job_service] = _override_service
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
