"""Tests for `/api/v1/violations` State Machine, RBAC, stats, export, snapshot, and health."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy.orm import Session

from visionflow.core.security import create_access_token, hash_password
from visionflow.db.models import Camera, User, Violation


def _make_user(db_session: Session, *, email: str, role: str) -> tuple[User, dict[str, str]]:
    user = User(
        full_name=role.title(),
        email=email,
        hashed_password=hash_password("password123"),
        role=role,
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    token = create_access_token(subject=str(user.id))
    return user, {"Authorization": f"Bearer {token}"}


def _seed_violation(
    db_session: Session,
    *,
    camera: Camera,
    snapshot_path: Path,
    rule_type: str = "no_gloves",
    label: str = "Bare Hand",
    status: str = "pending_review",
) -> Violation:
    v = Violation(
        camera_id=camera.id,
        rule_type=rule_type,
        label=label,
        confidence=0.82,
        severity="high" if rule_type == "no_gloves" else "medium",
        snapshot_path=str(snapshot_path),
        status=status,
    )
    db_session.add(v)
    db_session.commit()
    db_session.refresh(v)
    return v


def test_violation_lifecycle_confirm_and_manager_action(
    anon_client: TestClient,
    db_session: Session,
    tmp_path: Path,
) -> None:
    qa_user, qa_headers = _make_user(db_session, email="qa@vf.ai", role="qa_reviewer")
    _, mgr_headers = _make_user(db_session, email="mgr@vf.ai", role="branch_manager")

    cam = Camera(
        name="Kitchen 1",
        branch_name="Zamalek",
        rtsp_url="rtsp://mediamtx:8554/kitchen1",
    )
    db_session.add(cam)
    db_session.commit()
    db_session.refresh(cam)

    snap_file = tmp_path / "snap1.jpg"
    Image.new("RGB", (320, 240), color=(200, 50, 50)).save(snap_file, format="JPEG")
    v = _seed_violation(db_session, camera=cam, snapshot_path=snap_file)

    # Illegal transition: pending_review -> action_logged
    bad_action = anon_client.post(
        f"/api/v1/violations/{v.id}/action",
        headers=mgr_headers,
        json={"manager_action": "verbal_warning"},
    )
    assert bad_action.status_code == 409

    # RBAC: branch_manager cannot confirm
    forbidden_confirm = anon_client.post(
        f"/api/v1/violations/{v.id}/confirm",
        headers=mgr_headers,
        json={"staff_note": "No"},
    )
    assert forbidden_confirm.status_code == 403

    # Valid transition: pending_review -> confirmed
    confirm_res = anon_client.post(
        f"/api/v1/violations/{v.id}/confirm",
        headers=qa_headers,
        json={"staff_note": "Morning prep shift"},
    )
    assert confirm_res.status_code == 200
    assert confirm_res.json()["status"] == "confirmed"
    assert confirm_res.json()["reviewed_by"] == qa_user.id
    assert confirm_res.json()["staff_note"] == "Morning prep shift"

    # Illegal transition: confirmed -> dismissed
    bad_dismiss = anon_client.post(
        f"/api/v1/violations/{v.id}/dismiss",
        headers=qa_headers,
    )
    assert bad_dismiss.status_code == 409

    # RBAC: qa_reviewer cannot log manager action
    forbidden_action = anon_client.post(
        f"/api/v1/violations/{v.id}/action",
        headers=qa_headers,
        json={"manager_action": "verbal_warning"},
    )
    assert forbidden_action.status_code == 403

    # Valid transition: confirmed -> action_logged
    action_res = anon_client.post(
        f"/api/v1/violations/{v.id}/action",
        headers=mgr_headers,
        json={"manager_action": "written_warning"},
    )
    assert action_res.status_code == 200
    assert action_res.json()["status"] == "action_logged"
    assert action_res.json()["manager_action"] == "written_warning"

    # Illegal transition: action_logged -> confirmed
    reconfirm = anon_client.post(
        f"/api/v1/violations/{v.id}/confirm",
        headers=qa_headers,
    )
    assert reconfirm.status_code == 409

    # Snapshot serving
    snap_res = anon_client.get(f"/api/v1/violations/{v.id}/snapshot", headers=mgr_headers)
    assert snap_res.status_code == 200
    assert snap_res.headers["content-type"].startswith("image/")


def test_violation_dismiss_stats_export_and_health(
    anon_client: TestClient,
    db_session: Session,
    tmp_path: Path,
) -> None:
    _, qa_headers = _make_user(db_session, email="qa2@vf.ai", role="qa_reviewer")
    cam = Camera(
        name="Kitchen 2",
        branch_name="Maadi",
        rtsp_url="rtsp://mediamtx:8554/kitchen2",
    )
    db_session.add(cam)
    db_session.commit()
    db_session.refresh(cam)

    snap_file = tmp_path / "snap2.jpg"
    Image.new("RGB", (320, 240), color=(50, 150, 50)).save(snap_file, format="JPEG")
    v1 = _seed_violation(db_session, camera=cam, snapshot_path=snap_file, rule_type="no_gloves", label="Bare Hand")
    v2 = _seed_violation(db_session, camera=cam, snapshot_path=snap_file, rule_type="no_gloves", label="Bare Hand")

    # Dismiss v1
    dismiss_res = anon_client.post(
        f"/api/v1/violations/{v1.id}/dismiss",
        headers=qa_headers,
        json={"staff_note": "Reflection on stainless steel"},
    )
    assert dismiss_res.status_code == 200
    assert dismiss_res.json()["status"] == "dismissed"

    # Illegal transition: dismissed -> confirmed
    bad_reconfirm = anon_client.post(f"/api/v1/violations/{v1.id}/confirm", headers=qa_headers)
    assert bad_reconfirm.status_code == 409

    # Confirm v2
    assert anon_client.post(f"/api/v1/violations/{v2.id}/confirm", headers=qa_headers).status_code == 200

    # Stats endpoint
    stats_res = anon_client.get("/api/v1/violations/stats", headers=qa_headers)
    assert stats_res.status_code == 200
    stats = stats_res.json()
    assert stats["total"] == 2
    assert stats["by_status"]["dismissed"] == 1
    assert stats["by_status"]["confirmed"] == 1
    assert stats["confirmation_rate"] == 0.5

    # Export JSON and CSV
    json_export = anon_client.get("/api/v1/violations/export?format=json", headers=qa_headers)
    assert json_export.status_code == 200
    assert len(json_export.json()) == 2

    csv_export = anon_client.get("/api/v1/violations/export?format=csv", headers=qa_headers)
    assert csv_export.status_code == 200
    assert "text/csv" in csv_export.headers["content-type"]
    assert "Bare Hand" in csv_export.text

    # Health probes
    assert anon_client.get("/health/live").status_code == 200
    ready_res = anon_client.get("/health/ready")
    assert ready_res.status_code == 200
    assert ready_res.json()["checks"]["database"] == "ok"
