"""API tests for VisionFlow health, dashboard, JSON jobs CRUD, and video uploads."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

from fastapi.testclient import TestClient


def test_health_and_dashboard(client: TestClient) -> None:
    health_res = client.get("/health")
    assert health_res.status_code == 200
    assert health_res.json() == {"status": "ok"}

    ui_res = client.get("/")
    assert ui_res.status_code == 200
    assert "VisionFlow" in ui_res.text


def test_create_get_update_delete_job(client: TestClient) -> None:
    # Create
    create_res = client.post(
        "/api/v1/jobs",
        json={
            "title": "Main Gate Morning",
            "video_source": "rtsp://cam-01/live",
            "description": "Rush hour traffic count",
        },
    )
    assert create_res.status_code == 201
    created = create_res.json()
    assert created["status"] == "pending"
    job_id = created["id"]

    # Get by ID
    get_res = client.get(f"/api/v1/jobs/{job_id}")
    assert get_res.status_code == 200
    assert get_res.json()["title"] == "Main Gate Morning"

    # Partial update (PATCH)
    patch_res = client.patch(f"/api/v1/jobs/{job_id}", json={"status": "completed"})
    assert patch_res.status_code == 200
    assert patch_res.json()["status"] == "completed"

    # Delete
    del_res = client.delete(f"/api/v1/jobs/{job_id}")
    assert del_res.status_code == 204

    # Verify 404 after delete
    missing_res = client.get(f"/api/v1/jobs/{job_id}")
    assert missing_res.status_code == 404


def test_list_jobs_pagination_and_filtering(client: TestClient) -> None:
    r1 = client.post("/api/v1/jobs", json={"title": "Clip One", "video_source": "a.mp4"})
    r2 = client.post("/api/v1/jobs", json={"title": "Clip Two", "video_source": "b.mp4"})
    r3 = client.post("/api/v1/jobs", json={"title": "Clip Three", "video_source": "c.mp4"})
    assert r1.status_code == r2.status_code == r3.status_code == 201

    client.patch(f"/api/v1/jobs/{r2.json()['id']}", json={"status": "completed"})

    all_res = client.get("/api/v1/jobs?limit=2&offset=0&sort=asc")
    assert all_res.status_code == 200
    body = all_res.json()
    assert body["total"] == 3
    assert len(body["items"]) == 2

    filtered = client.get("/api/v1/jobs?status=completed")
    assert filtered.status_code == 200
    assert filtered.json()["total"] == 1
    assert filtered.json()["items"][0]["title"] == "Clip Two"


def test_upload_video_endpoint(client: TestClient) -> None:
    fake_mp4 = BytesIO(b"\x00\x00\x00\x18ftypmp42")
    res = client.post(
        "/api/v1/jobs/upload",
        data={"title": "Uploaded Street Clip", "description": "Test upload"},
        files={"file": ("street.mp4", fake_mp4, "video/mp4")},
    )
    assert res.status_code == 201
    job = res.json()
    assert job["title"] == "Uploaded Street Clip"
    assert job["video_source"].endswith("_street.mp4")
    assert Path(job["video_source"]).exists()


def test_upload_invalid_extension_returns_400(client: TestClient) -> None:
    res = client.post(
        "/api/v1/jobs/upload",
        data={"title": "Bad File Upload"},
        files={"file": ("notes.txt", BytesIO(b"hello"), "text/plain")},
    )
    assert res.status_code == 400
    assert "Unsupported video format" in res.json()["detail"]


def test_validation_error_returns_422(client: TestClient) -> None:
    res = client.post("/api/v1/jobs", json={"title": "ab", "video_source": "a.mp4"})
    assert res.status_code == 422
