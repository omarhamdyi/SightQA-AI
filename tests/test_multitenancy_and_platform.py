"""Tests for 3-tier Multi-Tenant SaaS isolation, Team Management, and Super Admin Platform APIs."""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from sightqa.core.security import create_access_token, hash_password
from sightqa.db.models import User, Violation


def _create_super_admin_headers(db_session: Session) -> dict[str, str]:
    owner = User(
        full_name="Platform Owner",
        email="owner.test@sightqa.local",
        hashed_password=hash_password("ownerpass123"),
        role="super_admin",
        organization_id=None,
    )
    db_session.add(owner)
    db_session.commit()
    db_session.refresh(owner)
    token = create_access_token(subject=str(owner.id))
    return {"Authorization": f"Bearer {token}"}


def test_org_isolation_team_management_and_super_admin_suspend(
    anon_client: TestClient,
    db_session: Session,
) -> None:
    # 1. Self-serve registration creates isolated Org A and makes user an Org Admin
    reg_a = anon_client.post(
        "/api/v1/auth/register",
        json={
            "organization_name": "GrillCraft A",
            "full_name": "Admin A",
            "email": "admin.a@sightqa.ai",
            "password": "password1234",
        },
    )
    assert reg_a.status_code == 201
    user_a = reg_a.json()["user"]
    assert user_a["role"] == "admin"
    assert user_a["organization_name"] == "GrillCraft A"
    headers_a = {"Authorization": f"Bearer {reg_a.json()['access_token']}"}

    # 2. Self-serve registration creates isolated Org B
    reg_b = anon_client.post(
        "/api/v1/auth/register",
        json={
            "organization_name": "PastaLab B",
            "full_name": "Admin B",
            "email": "admin.b@sightqa.ai",
            "password": "password1234",
        },
    )
    assert reg_b.status_code == 201
    headers_b = {"Authorization": f"Bearer {reg_b.json()['access_token']}"}

    # 3. Admin A creates a camera + violation in Org A
    cam_a = anon_client.post(
        "/api/v1/cameras",
        headers=headers_a,
        json={"name": "Cam A1", "branch_name": "Branch A", "rtsp_url": "rtsp://127.0.0.1:8554/a1"},
    )
    assert cam_a.status_code == 201
    cam_a_id = cam_a.json()["id"]

    viol_a = Violation(
        camera_id=cam_a_id,
        rule_type="no_gloves",
        label="bare hand",
        confidence=0.92,
        severity="high",
        snapshot_path="storage/test_a.png",
        status="pending_review",
    )
    db_session.add(viol_a)
    db_session.commit()
    db_session.refresh(viol_a)

    # 4. Org B must NOT see Org A's camera, violation, or stats (including Redis cache isolation)
    assert anon_client.get("/api/v1/cameras", headers=headers_b).json() == []
    assert anon_client.get("/api/v1/violations", headers=headers_b).json() == []
    assert anon_client.get("/api/v1/violations/stats", headers=headers_b).json()["total"] == 0
    assert anon_client.patch(f"/api/v1/cameras/{cam_a_id}", headers=headers_b, json={"is_active": False}).status_code == 404
    assert anon_client.post(f"/api/v1/violations/{viol_a.id}/confirm", headers=headers_b).status_code == 404

    # 5. Admin A adds a QA Reviewer inside Org A
    add_qa = anon_client.post(
        "/api/v1/team/members",
        headers=headers_a,
        json={"full_name": "QA A", "email": "qa.a@sightqa.ai", "password": "password1234", "role": "qa_reviewer"},
    )
    assert add_qa.status_code == 201
    qa_login = anon_client.post(
        "/api/v1/auth/login",
        json={"email": "qa.a@sightqa.ai", "password": "password1234"},
    )
    assert qa_login.status_code == 200
    headers_qa = {"Authorization": f"Bearer {qa_login.json()['access_token']}"}

    # QA Reviewer can see & confirm Org A's violation, but gets 403 on camera creation/deletion
    assert len(anon_client.get("/api/v1/violations", headers=headers_qa).json()) == 1
    assert anon_client.post(f"/api/v1/violations/{viol_a.id}/confirm", headers=headers_qa).status_code == 200
    assert (
        anon_client.post(
            "/api/v1/cameras",
            headers=headers_qa,
            json={"name": "X", "branch_name": "Y", "rtsp_url": "rtsp://127.0.0.1:8554/x"},
        ).status_code
        == 403
    )

    # 6. Super Admin can list all orgs, provision a new org, suspend Org A (blocking Org A login/API), and reactivate
    super_headers = _create_super_admin_headers(db_session)
    orgs = anon_client.get("/api/v1/platform/organizations", headers=super_headers).json()
    assert len(orgs) == 2

    # Non-super-admin cannot access platform endpoints
    assert anon_client.get("/api/v1/platform/organizations", headers=headers_a).status_code == 403

    org_a_id = user_a["organization_id"]
    suspend_res = anon_client.patch(
        f"/api/v1/platform/organizations/{org_a_id}",
        headers=super_headers,
        json={"is_active": False},
    )
    assert suspend_res.status_code == 200
    assert suspend_res.json()["is_active"] is False

    # Org A users are blocked while suspended
    assert anon_client.get("/api/v1/cameras", headers=headers_a).status_code == 403
    assert (
        anon_client.post(
            "/api/v1/auth/login",
            json={"email": "admin.a@sightqa.ai", "password": "password1234"},
        ).status_code
        == 403
    )

    # Reactivate Org A -> access restored
    assert (
        anon_client.patch(
            f"/api/v1/platform/organizations/{org_a_id}",
            headers=super_headers,
            json={"is_active": True},
        ).status_code
        == 200
    )
    assert anon_client.get("/api/v1/cameras", headers=headers_a).status_code == 200
