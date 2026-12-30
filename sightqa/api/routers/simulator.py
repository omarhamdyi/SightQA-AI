"""Testing endpoints (`/api/v1/simulator`) to publish sample/uploaded videos as live RTSP streams."""

from __future__ import annotations

import os
import shutil
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status

from sightqa.api.routers.auth import get_current_user
from sightqa.db.models import User
from sightqa.services.stream_simulator import VIDEO_EXTENSIONS, StreamSimulatorManager, stream_simulator

router = APIRouter(prefix="/api/v1/simulator", tags=["Stream Simulator (Testing)"])


def get_simulator() -> StreamSimulatorManager:
    """Dependency returning the StreamSimulatorManager singleton."""
    return stream_simulator


def _ensure_enabled() -> None:
    if os.getenv("ENABLE_STREAM_SIMULATOR", "true").lower() != "true":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Stream Simulator is disabled in this environment",
        )


@router.get("/samples")
def list_sample_videos(
    _: User = Depends(get_current_user),
    manager: StreamSimulatorManager = Depends(get_simulator),
) -> dict[str, list[str]]:
    """List built-in sample videos available for RTSP simulation."""
    _ensure_enabled()
    return {"samples": manager.list_samples()}


def _org_scope(user: User) -> int | None:
    return None if user.role == "super_admin" else user.organization_id


@router.get("/streams")
def list_simulated_streams(
    current_user: User = Depends(get_current_user),
    manager: StreamSimulatorManager = Depends(get_simulator),
) -> list[dict[str, str]]:
    """List active simulated RTSP streams scoped to the user's organization."""
    _ensure_enabled()
    return manager.list_streams(organization_id=_org_scope(current_user))


@router.post("/streams", status_code=status.HTTP_201_CREATED)
def start_simulated_stream(
    stream_name: str | None = Form(default=None),
    sample_name: str | None = Form(default=None),
    file: UploadFile | None = File(default=None),
    current_user: User = Depends(get_current_user),
    manager: StreamSimulatorManager = Depends(get_simulator),
) -> dict[str, str]:
    """Start a looping live RTSP stream on MediaMTX from a sample or uploaded video."""
    _ensure_enabled()

    if file is not None and file.filename:
        ext = Path(file.filename).suffix.lower()
        if ext not in VIDEO_EXTENSIONS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported video format '{ext}'. Allowed: {sorted(VIDEO_EXTENSIONS)}",
            )
        manager.uploads_dir.mkdir(parents=True, exist_ok=True)
        safe_name = Path(file.filename).name
        dest = manager.uploads_dir / f"sim_{uuid.uuid4().hex[:8]}_{safe_name}"
        with dest.open("wb") as out:
            shutil.copyfileobj(file.file, out)
        video_path = dest
        source_label = safe_name
    elif sample_name:
        safe_sample = Path(sample_name).name
        candidate = (manager.samples_dir / safe_sample).resolve()
        samples_root = manager.samples_dir.resolve()
        if not str(candidate).startswith(str(samples_root)) or not candidate.is_file():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Sample video '{safe_sample}' not found",
            )
        video_path = candidate
        source_label = safe_sample
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Provide either a sample_name or a video file",
        )

    try:
        return manager.start_stream(
            stream_name=stream_name,
            video_path=video_path,
            source_label=source_label,
            organization_id=_org_scope(current_user),
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.delete("/streams/{stream_name}", status_code=status.HTTP_204_NO_CONTENT)
def stop_simulated_stream(
    stream_name: str,
    current_user: User = Depends(get_current_user),
    manager: StreamSimulatorManager = Depends(get_simulator),
) -> None:
    """Stop an active simulated RTSP stream."""
    _ensure_enabled()
    if not manager.stop_stream(stream_name, organization_id=_org_scope(current_user)):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Simulated stream '{stream_name}' is not running",
        )
