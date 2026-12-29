"""Tests for SightQA Gloves Rule Engine, VisionWorker + Redis cooldown, Escalation & Notifier."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

import httpx
from PIL import Image
import pytest
from sqlalchemy.orm import Session, sessionmaker

from sightqa.db.models import Camera, Detection, Job, User, Violation
from sightqa.inference_grpc.detector import DetectionResult
from sightqa.infra.rabbitmq import InMemoryPublisher
from sightqa.infra.redis_client import InMemoryRedisStore
from sightqa.notifier.dispatcher import NotificationDispatcher
from sightqa.repositories.violation_repository import ViolationRepository
from sightqa.services.violation_service import ViolationService
from sightqa.worker.rule_engine import evaluate_gloves_rule
from sightqa.worker.vision_worker import VisionWorker


class _FakeInferenceClient:
    def __init__(self, detections: list[DetectionResult]) -> None:
        self._detections = detections

    def detect_frame_bytes(
        self,
        *,
        job_id: str,
        frame_number: int,
        image_bytes: bytes,
    ) -> tuple[str, list[DetectionResult]]:
        return "fake-gloves-yolo", list(self._detections)


def _sample_jpeg_bytes() -> bytes:
    buf = BytesIO()
    Image.new("RGB", (640, 480), color=(30, 60, 90)).save(buf, format="JPEG")
    return buf.getvalue()


def test_evaluate_gloves_rule_filters_correctly() -> None:
    bare_high = DetectionResult("Bare Hand", 0.72, 10, 20, 80, 70)
    bare_low = DetectionResult("Bare Hand", 0.30, 10, 20, 80, 70)
    glove = DetectionResult("Glove", 0.95, 100, 20, 80, 70)

    assert evaluate_gloves_rule([glove, bare_high], ["no_gloves"], conf_threshold=0.45) == bare_high
    assert evaluate_gloves_rule([glove, bare_low], ["no_gloves"], conf_threshold=0.45) is None
    assert evaluate_gloves_rule([glove], ["no_gloves"], conf_threshold=0.45) is None
    assert evaluate_gloves_rule([bare_high], [], conf_threshold=0.45) is None


def test_vision_worker_records_violation_and_deduplicates_with_redis(
    db_session: Session,
    tmp_path: Path,
) -> None:
    cam = Camera(
        name="Prep Station 1",
        branch_name="Zamalek",
        rtsp_url="rtsp://mediamtx:8554/prep1",
        rules_enabled=["no_gloves"],
        is_active=True,
        shadow_mode=True,
    )
    db_session.add(cam)
    db_session.commit()
    db_session.refresh(cam)

    bind = db_session.get_bind()
    factory = sessionmaker(bind=bind, autoflush=False, autocommit=False)
    redis_store = InMemoryRedisStore()
    fake_grpc = _FakeInferenceClient(
        [
            DetectionResult("Bare Hand", 0.79, 50, 60, 90, 80),
            DetectionResult("Glove", 0.92, 220, 60, 85, 80),
        ]
    )

    worker = VisionWorker(
        db_factory=factory,
        inference_client=fake_grpc,
        redis_store=redis_store,
        storage_dir=tmp_path / "storage",
        cooldown_seconds=120,
        conf_threshold=0.45,
    )

    frame_bytes = _sample_jpeg_bytes()
    first = worker.process_frame(camera_id=cam.id, frame_bytes=frame_bytes, frame_number=1)
    assert first is not None
    assert first.status == "pending_review"
    assert first.rule_type == "no_gloves"
    assert first.label == "Bare Hand"
    assert Path(first.snapshot_path).is_file()

    # Second bare-hand frame within cooldown window must be deduplicated
    second = worker.process_frame(camera_id=cam.id, frame_bytes=frame_bytes, frame_number=2)
    assert second is None
    assert db_session.query(Violation).count() == 1


def test_confirm_publishes_notification_only_when_not_in_shadow_mode(
    db_session: Session,
    tmp_path: Path,
) -> None:
    qa = User(full_name="QA", email="qa@sightqa.ai", hashed_password="x", role="qa_reviewer")
    shadow_cam = Camera(
        name="Shadow Kitchen",
        branch_name="Maadi",
        rtsp_url="rtsp://mediamtx:8554/s",
        shadow_mode=True,
    )
    live_cam = Camera(
        name="Live Kitchen",
        branch_name="Maadi",
        rtsp_url="rtsp://mediamtx:8554/l",
        shadow_mode=False,
    )
    db_session.add_all([qa, shadow_cam, live_cam])
    db_session.commit()

    snap = tmp_path / "snap.jpg"
    snap.write_bytes(_sample_jpeg_bytes())

    v_shadow = Violation(
        camera_id=shadow_cam.id,
        rule_type="no_gloves",
        label="Bare Hand",
        confidence=0.81,
        severity="high",
        snapshot_path=str(snap),
    )
    v_live = Violation(
        camera_id=live_cam.id,
        rule_type="no_gloves",
        label="Bare Hand",
        confidence=0.88,
        severity="high",
        snapshot_path=str(snap),
    )
    db_session.add_all([v_shadow, v_live])
    db_session.commit()

    publisher = InMemoryPublisher()
    cache = InMemoryRedisStore()
    cache.set_json("violations:list", [{"id": 1}])
    service = ViolationService(ViolationRepository(db_session), publisher=publisher, cache=cache)

    service.confirm(v_shadow.id, reviewer_id=qa.id, staff_note="Shadow calibration")
    assert len(publisher.notifications) == 0
    assert cache.get_json("violations:list") is None

    service.confirm(v_live.id, reviewer_id=qa.id, staff_note="Escalated")
    assert len(publisher.notifications) == 1
    assert publisher.notifications[0]["camera_name"] == "Live Kitchen"
    assert publisher.notifications[0]["violation_id"] == v_live.id


def test_notification_dispatcher_delivers_webhook_and_telegram(tmp_path: Path) -> None:
    snap = tmp_path / "evidence.jpg"
    snap.write_bytes(_sample_jpeg_bytes())

    captured_requests: list[tuple[str, str]] = []

    def _mock_handler(request: httpx.Request) -> httpx.Response:
        captured_requests.append((request.method, str(request.url)))
        return httpx.Response(200, json={"ok": True})

    client = httpx.Client(transport=httpx.MockTransport(_mock_handler))
    dispatcher = NotificationDispatcher(
        http_client=client,
        telegram_bot_token="123:ABC",
        telegram_chat_id="999",
        webhook_url="https://hooks.example.com/sightqa",
    )

    result = dispatcher.deliver(
        {
            "violation_id": 7,
            "camera_id": 2,
            "camera_name": "Kitchen 1 - Prep",
            "branch_name": "Nasr City",
            "label": "Bare Hand",
            "confidence": 0.84,
            "snapshot_path": str(snap),
            "staff_note": "Morning shift",
        }
    )

    assert result == {"webhook": True, "telegram": True}
    assert ("POST", "https://hooks.example.com/sightqa") in captured_requests
    assert ("POST", "https://api.telegram.org/bot123:ABC/sendPhoto") in captured_requests


def test_process_clip_job_without_camera_id_auto_attaches_and_completes(
    db_session: Session,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    job = Job(title="Uploaded Demo", video_source="uploads/demo.mp4", status="pending", camera_id=None)
    db_session.add(job)
    db_session.commit()
    db_session.refresh(job)

    frame_bytes = _sample_jpeg_bytes()

    def _fake_ffmpeg(cmd: list[str], **_kwargs: object) -> None:
        pattern = Path(cmd[-1])
        out_dir = pattern.parent
        (out_dir / "frame_00001.jpg").write_bytes(frame_bytes)
        (out_dir / "frame_00002.jpg").write_bytes(frame_bytes)

    monkeypatch.setattr("sightqa.worker.vision_worker.subprocess.run", _fake_ffmpeg)

    bind = db_session.get_bind()
    factory = sessionmaker(bind=bind, autoflush=False, autocommit=False)
    worker = VisionWorker(
        db_factory=factory,
        inference_client=_FakeInferenceClient([DetectionResult("Bare Hand", 0.86, 40, 50, 90, 80)]),
        redis_store=InMemoryRedisStore(),
        storage_dir=tmp_path / "storage",
        cooldown_seconds=120,
    )

    created_count = worker.process_clip_job(job.id)
    db_session.refresh(job)

    assert created_count == 1
    assert job.status == "completed"
    assert job.camera_id is not None
    assert db_session.query(Violation).count() == 1
    assert db_session.query(Detection).filter(Detection.job_id == job.id).count() == 2


def test_notification_dispatcher_uses_per_camera_alert_channel(tmp_path: Path) -> None:
    snap = tmp_path / "alert_per_cam.jpg"
    snap.write_bytes(_sample_jpeg_bytes())
    captured_requests: list[tuple[str, str, bytes]] = []

    def _mock_handler(request: httpx.Request) -> httpx.Response:
        captured_requests.append((request.method, str(request.url), request.content))
        return httpx.Response(200, json={"ok": True})

    client = httpx.Client(transport=httpx.MockTransport(_mock_handler))
    dispatcher = NotificationDispatcher(
        http_client=client,
        telegram_bot_token="123:ABC",
        telegram_chat_id="",
        webhook_url="",
    )

    tg_res = dispatcher.deliver(
        {
            "violation_id": 11,
            "camera_id": 3,
            "camera_name": "Kitchen 2",
            "branch_name": "elra3i",
            "alert_channel": "telegram://-100987654321",
            "label": "Bare Hand",
            "confidence": 0.91,
            "snapshot_path": str(snap),
        }
    )
    assert tg_res == {"webhook": False, "telegram": True}
    assert captured_requests[0][0] == "POST"
    assert captured_requests[0][1] == "https://api.telegram.org/bot123:ABC/sendPhoto"
    assert b"-100987654321" in captured_requests[0][2]

    wh_res = dispatcher.deliver(
        {
            "violation_id": 12,
            "camera_id": 3,
            "camera_name": "Kitchen 2",
            "branch_name": "elra3i",
            "alert_channel": "https://hooks.example.com/camera3",
            "label": "Bare Hand",
            "confidence": 0.88,
            "snapshot_path": str(snap),
        }
    )
    assert wh_res == {"webhook": True, "telegram": False}
    assert captured_requests[1][1] == "https://hooks.example.com/camera3"
