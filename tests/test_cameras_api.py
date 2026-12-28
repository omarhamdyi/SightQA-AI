"""Tests for `/api/v1/cameras` RBAC and RTSP credential masking."""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from visionflow.core.security import create_access_token, hash_password
from visionflow.db.models import User


def _create_user_headers(db_session: Session, *, email: str, role: str) -> dict[str, str]:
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
    return {"Authorization": f"Bearer {token}"}


def test_admin_can_create_list_and_patch_cameras_with_masked_rtsp(
    anon_client: TestClient,
    db_session: Session,
) -> None:
    admin_headers = _create_user_headers(db_session, email="admin@visionflow.ai", role="admin")

    create_res = anon_client.post(
        "/api/v1/cameras",
        headers=admin_headers,
        json={
            "name": "Kitchen 1 - Prep",
            "branch_name": "Nasr City",
            "rtsp_url": "rtsp://admin:supersecret@10.0.0.5:554/ch1",
            "rules_enabled": ["no_gloves"],
            "is_active": True,
            "shadow_mode": True,
        },
    )
    assert create_res.status_code == 201
    created = create_res.json()
    assert created["rtsp_url"] == "rtsp://***:***@10.0.0.5:554/ch1"
    assert "supersecret" not in create_res.text
    cam_id = created["id"]

    list_res = anon_client.get("/api/v1/cameras", headers=admin_headers)
    assert list_res.status_code == 200
    assert len(list_res.json()) == 1
    assert list_res.json()[0]["rtsp_url"] == "rtsp://***:***@10.0.0.5:554/ch1"

    patch_res = anon_client.patch(
        f"/api/v1/cameras/{cam_id}",
        headers=admin_headers,
        json={"shadow_mode": False, "rules_enabled": ["no_gloves"]},
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["shadow_mode"] is False
    assert patch_res.json()["rules_enabled"] == ["no_gloves"]
    assert "supersecret" not in patch_res.text

    # Unsupported v2 rule is rejected in v1 (gloves only)
    invalid_rule_res = anon_client.patch(
        f"/api/v1/cameras/{cam_id}",
        headers=admin_headers,
        json={"rules_enabled": ["no_hairnet"]},
    )
    assert invalid_rule_res.status_code == 422


def test_non_admin_cannot_create_or_update_cameras_but_can_list(
    anon_client: TestClient,
    db_session: Session,
) -> None:
    admin_headers = _create_user_headers(db_session, email="admin2@visionflow.ai", role="admin")
    qa_headers = _create_user_headers(db_session, email="qa@visionflow.ai", role="qa_reviewer")
    mgr_headers = _create_user_headers(db_session, email="mgr@visionflow.ai", role="branch_manager")

    cam_res = anon_client.post(
        "/api/v1/cameras",
        headers=admin_headers,
        json={
            "name": "Kitchen 2 - Grill",
            "branch_name": "Maadi",
            "rtsp_url": "rtsp://cam:pass123@192.168.1.20:554/live",
        },
    )
    assert cam_res.status_code == 201
    cam_id = cam_res.json()["id"]

    for headers in (qa_headers, mgr_headers):
        res_post = anon_client.post(
            "/api/v1/cameras",
            headers=headers,
            json={
                "name": "Unauthorized",
                "branch_name": "X",
                "rtsp_url": "rtsp://127.0.0.1:8554/test",
            },
        )
        assert res_post.status_code == 403

        res_patch = anon_client.patch(
            f"/api/v1/cameras/{cam_id}",
            headers=headers,
            json={"is_active": False},
        )
        assert res_patch.status_code == 403

        res_get = anon_client.get("/api/v1/cameras", headers=headers)
        assert res_get.status_code == 200
        assert res_get.json()[0]["rtsp_url"] == "rtsp://***:***@192.168.1.20:554/live"
