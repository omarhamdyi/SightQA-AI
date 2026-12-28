"""Integration tests for Redis cache-aside, login rate limiting, RabbitMQ job publishing, and secrets."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from sightqa.core.config import DEFAULT_JWT_SECRET, settings, validate_production_secrets
from sightqa.core.security import create_access_token, hash_password
from sightqa.db.models import Camera, User, Violation
from sightqa.infra.rabbitmq import InMemoryPublisher
from sightqa.infra.redis_client import InMemoryRedisStore


def test_violations_cache_aside_and_invalidation(
    anon_client: TestClient,
    db_session: Session,
    redis_store: InMemoryRedisStore,
    event_publisher: InMemoryPublisher,
) -> None:
    qa = User(full_name="QA", email="qa-cache@sightqa.ai", hashed_password="x", role="qa_reviewer")
    cam = Camera(
        name="Prep 1",
        branch_name="Dokki",
        rtsp_url="rtsp://mediamtx:8554/prep1",
        shadow_mode=False,
    )
    db_session.add_all([qa, cam])
    db_session.commit()
    db_session.refresh(qa)
    db_session.refresh(cam)

    v = Violation(
        camera_id=cam.id,
        rule_type="no_gloves",
        label="Bare Hand",
        confidence=0.85,
        severity="high",
        snapshot_path="/tmp/nonexistent.jpg",
    )
    db_session.add(v)
    db_session.commit()
    db_session.refresh(v)

    headers = {"Authorization": f"Bearer {create_access_token(subject=str(qa.id))}"}

    # 1st GET populates Redis cache
    res1 = anon_client.get("/api/v1/violations", headers=headers)
    assert res1.status_code == 200
    assert len(res1.json()) == 1
    cache_key = "violations:list:None:None:None:None:50:0"
    assert redis_store.get_json(cache_key) is not None

    # Confirming invalidates cache and publishes alert to RabbitMQ
    confirm_res = anon_client.post(
        f"/api/v1/violations/{v.id}/confirm",
        headers=headers,
        json={"staff_note": "Confirmed"},
    )
    assert confirm_res.status_code == 200
    assert redis_store.get_json(cache_key) is None
    assert len(event_publisher.notifications) == 1


def test_login_rate_limiting_returns_429_after_10_attempts(anon_client: TestClient) -> None:
    anon_client.post(
        "/api/v1/auth/register",
        json={"full_name": "Rate User", "email": "rate@sightqa.ai", "password": "password123"},
    )
    for _ in range(10):
        res = anon_client.post(
            "/api/v1/auth/login",
            json={"email": "rate@sightqa.ai", "password": "wrongpassword"},
        )
        assert res.status_code == 401

    blocked = anon_client.post(
        "/api/v1/auth/login",
        json={"email": "rate@sightqa.ai", "password": "wrongpassword"},
    )
    assert blocked.status_code == 429


def test_upload_video_publishes_to_rabbitmq_and_returns_202(
    client: TestClient,
    event_publisher: InMemoryPublisher,
) -> None:
    res = client.post(
        "/api/v1/jobs/upload",
        data={"title": "Kitchen Clip Audit"},
        files={"file": ("clip.mp4", BytesIO(b"\x00\x00\x00\x18ftypmp42"), "video/mp4")},
    )
    assert res.status_code == 202
    job = res.json()
    assert len(event_publisher.video_jobs) == 1
    assert event_publisher.video_jobs[0]["job_id"] == job["id"]
    assert Path(event_publisher.video_jobs[0]["video_path"]).exists()


def test_readiness_and_production_secret_validation(
    anon_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ready = anon_client.get("/health/ready")
    assert ready.status_code == 200
    assert ready.json() == {"status": "ready", "checks": {"database": "ok", "redis": "ok"}}

    monkeypatch.setattr(settings, "env", "production")
    monkeypatch.setattr(settings, "jwt_secret_key", DEFAULT_JWT_SECRET)
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        validate_production_secrets()
