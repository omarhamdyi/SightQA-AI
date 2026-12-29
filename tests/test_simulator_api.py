"""Tests for `/api/v1/simulator` endpoints using an injected fake subprocess factory."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from sightqa.api.main import app
from sightqa.api.routers.simulator import get_simulator
from sightqa.core.security import create_access_token, hash_password
from sightqa.db.models import User
from sightqa.services.stream_simulator import StreamSimulatorManager


class _FakeProcess:
    def __init__(self, cmd: list[str], **_: Any) -> None:
        self.cmd = cmd
        self._alive = True

    def poll(self) -> int | None:
        return None if self._alive else 0

    def terminate(self) -> None:
        self._alive = False

    def wait(self, timeout: float | None = None) -> int:
        return 0

    def kill(self) -> None:
        self._alive = False


def _create_user_headers(db_session: Session) -> dict[str, str]:
    user = User(
        full_name="Sim Tester",
        email="sim@sightqa.ai",
        hashed_password=hash_password("password123"),
        role="qa_reviewer",
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    token = create_access_token(subject=str(user.id))
    return {"Authorization": f"Bearer {token}"}


def test_simulator_samples_start_list_and_stop(
    anon_client: TestClient,
    db_session: Session,
    tmp_path: Path,
) -> None:
    samples_dir = tmp_path / "samples"
    uploads_dir = tmp_path / "uploads"
    samples_dir.mkdir()
    (samples_dir / "demo_kitchen.mp4").write_bytes(b"fake-mp4-data")

    manager = StreamSimulatorManager(
        rtsp_base="rtsp://mediamtx:8554",
        samples_dir=samples_dir,
        uploads_dir=uploads_dir,
        popen_factory=lambda cmd, **kw: _FakeProcess(cmd, **kw),
    )
    app.dependency_overrides[get_simulator] = lambda: manager
    try:
        headers = _create_user_headers(db_session)

        samples_res = anon_client.get("/api/v1/simulator/samples", headers=headers)
        assert samples_res.status_code == 200
        assert samples_res.json()["samples"] == ["demo_kitchen.mp4"]

        start_res = anon_client.post(
            "/api/v1/simulator/streams",
            headers=headers,
            data={"stream_name": "kitchen_sim_1", "sample_name": "demo_kitchen.mp4"},
        )
        assert start_res.status_code == 201
        body = start_res.json()
        assert body["stream_name"] == "kitchen_sim_1"
        assert body["rtsp_url"] == "rtsp://mediamtx:8554/kitchen_sim_1"
        assert body["hls_url"] == "/live/kitchen_sim_1/index.m3u8"

        list_res = anon_client.get("/api/v1/simulator/streams", headers=headers)
        assert list_res.status_code == 200
        assert len(list_res.json()) == 1

        stop_res = anon_client.delete("/api/v1/simulator/streams/kitchen_sim_1", headers=headers)
        assert stop_res.status_code == 204

        assert anon_client.get("/api/v1/simulator/streams", headers=headers).json() == []
    finally:
        manager.stop_all()
        app.dependency_overrides.pop(get_simulator, None)
