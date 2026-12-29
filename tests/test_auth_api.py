"""API tests for JWT registration, login, profile lookup, and route protection."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_register_login_and_me(anon_client: TestClient) -> None:
    reg = anon_client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Sara Ali",
            "email": "sara@sightqa.ai",
            "password": "strongpassword123",
        },
    )
    assert reg.status_code == 201
    body = reg.json()
    assert body["token_type"] == "bearer"
    assert body["user"]["email"] == "sara@sightqa.ai"
    assert "hashed_password" not in body["user"]

    # Duplicate registration returns 409
    dup = anon_client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Sara Duplicate",
            "email": "sara@sightqa.ai",
            "password": "anotherpassword",
        },
    )
    assert dup.status_code == 409

    # Wrong password returns 401
    bad = anon_client.post(
        "/api/v1/auth/login",
        json={"email": "sara@sightqa.ai", "password": "wrongpassword"},
    )
    assert bad.status_code == 401

    # Valid login returns JWT that unlocks /me
    login = anon_client.post(
        "/api/v1/auth/login",
        json={"email": "sara@sightqa.ai", "password": "strongpassword123"},
    )
    assert login.status_code == 200
    token = login.json()["access_token"]

    me = anon_client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["full_name"] == "Sara Ali"


def test_jobs_endpoints_require_auth(anon_client: TestClient) -> None:
    assert anon_client.get("/api/v1/jobs").status_code == 401
    assert (
        anon_client.post("/api/v1/jobs", json={"title": "Test", "video_source": "a.mp4"}).status_code
        == 401
    )
    bad_token = anon_client.get(
        "/api/v1/jobs",
        headers={"Authorization": "Bearer not-a-valid-jwt"},
    )
    assert bad_token.status_code == 401


def test_user_ownership_authorization_returns_403(anon_client: TestClient) -> None:
    # Register User A and create a video job
    reg_a = anon_client.post(
        "/api/v1/auth/register",
        json={"full_name": "Alice", "email": "alice@sightqa.ai", "password": "password1234"},
    )
    token_a = reg_a.json()["access_token"]
    headers_a = {"Authorization": f"Bearer {token_a}"}

    job_res = anon_client.post(
        "/api/v1/jobs",
        json={"title": "Alice Gate Video", "video_source": "alice.mp4"},
        headers=headers_a,
    )
    assert job_res.status_code == 201
    job_id = job_res.json()["id"]

    # Register User B
    reg_b = anon_client.post(
        "/api/v1/auth/register",
        json={"full_name": "Bob", "email": "bob@sightqa.ai", "password": "password1234"},
    )
    token_b = reg_b.json()["access_token"]
    headers_b = {"Authorization": f"Bearer {token_b}"}

    # User B should NOT see Alice's video in list
    list_b = anon_client.get("/api/v1/jobs", headers=headers_b)
    assert list_b.status_code == 200
    assert list_b.json()["total"] == 0

    # User B should receive 403 Forbidden on Alice's job endpoints
    assert anon_client.get(f"/api/v1/jobs/{job_id}", headers=headers_b).status_code == 403
    assert anon_client.get(f"/api/v1/jobs/{job_id}/results", headers=headers_b).status_code == 403
    assert (
        anon_client.patch(
            f"/api/v1/jobs/{job_id}",
            json={"title": "Hacked Title"},
            headers=headers_b,
        ).status_code
        == 403
    )
    assert anon_client.delete(f"/api/v1/jobs/{job_id}", headers=headers_b).status_code == 403

    # Alice can fetch rich analytics for her own job
    res_a = anon_client.get(f"/api/v1/jobs/{job_id}/results", headers=headers_a)
    assert res_a.status_code == 200
    body = res_a.json()
    assert body["title"] == "Alice Gate Video"
    assert "counts_by_label" in body
    assert "timeline" in body
    assert "detections" in body


def test_update_profile_and_change_password(anon_client: TestClient) -> None:
    reg = anon_client.post(
        "/api/v1/auth/register",
        json={"full_name": "Omar Test", "email": "omar.pw@sightqa.ai", "password": "oldpassword123"},
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    patch_res = anon_client.patch(
        "/api/v1/auth/me",
        json={"full_name": "Omar Updated"},
        headers=headers,
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["full_name"] == "Omar Updated"

    bad_pw = anon_client.post(
        "/api/v1/auth/change-password",
        json={"current_password": "wrongpassword", "new_password": "newpassword123"},
        headers=headers,
    )
    assert bad_pw.status_code == 400

    good_pw = anon_client.post(
        "/api/v1/auth/change-password",
        json={"current_password": "oldpassword123", "new_password": "newpassword123"},
        headers=headers,
    )
    assert good_pw.status_code == 200

    login_new = anon_client.post(
        "/api/v1/auth/login",
        json={"email": "omar.pw@sightqa.ai", "password": "newpassword123"},
    )
    assert login_new.status_code == 200
