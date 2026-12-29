"""Kitchen & RTSP camera management endpoints (`/api/v1/cameras`)."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from sightqa.api.camera_schemas import CameraCreate, CameraResponse, CameraUpdate
from sightqa.api.deps import get_redis_store
from sightqa.api.routers.auth import get_current_user, require_roles
from sightqa.db.models import User
from sightqa.db.session import get_db
from sightqa.infra.redis_client import InMemoryRedisStore, RedisStore
from sightqa.repositories.camera_repository import CameraRepository

router = APIRouter(prefix="/api/v1/cameras", tags=["Cameras"])


def get_camera_repository(db: Session = Depends(get_db)) -> CameraRepository:
    """Dependency factory returning a CameraRepository."""
    return CameraRepository(db)


@router.post("", response_model=CameraResponse, status_code=status.HTTP_201_CREATED)
def create_camera(
    payload: CameraCreate,
    _: User = Depends(require_roles("admin")),
    repo: CameraRepository = Depends(get_camera_repository),
) -> CameraResponse:
    """Register a new kitchen RTSP camera (admin only)."""
    camera = repo.create(
        name=payload.name.strip(),
        branch_name=payload.branch_name.strip(),
        rtsp_url=payload.rtsp_url.strip(),
        alert_channel=payload.alert_channel.strip() if payload.alert_channel else None,
        rules_enabled=payload.rules_enabled,
        is_active=payload.is_active,
        shadow_mode=payload.shadow_mode,
    )
    return CameraResponse.model_validate(camera)


@router.get("", response_model=list[CameraResponse])
def list_cameras(
    active_only: bool | None = Query(default=None),
    _: User = Depends(get_current_user),
    repo: CameraRepository = Depends(get_camera_repository),
) -> list[CameraResponse]:
    """List registered kitchens/cameras with masked RTSP credentials."""
    cameras = repo.list_all(active_only=active_only)
    return [CameraResponse.model_validate(cam) for cam in cameras]


@router.patch("/{camera_id}", response_model=CameraResponse)
def update_camera(
    camera_id: int,
    payload: CameraUpdate,
    _: User = Depends(require_roles("admin")),
    repo: CameraRepository = Depends(get_camera_repository),
) -> CameraResponse:
    """Update camera active status, shadow mode, or enabled rules (admin only)."""
    camera = repo.get_by_id(camera_id)
    if camera is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Camera {camera_id} not found",
        )
    updated = repo.update(
        camera,
        **payload.model_dump(exclude_unset=True),
    )
    return CameraResponse.model_validate(updated)


@router.delete("/{camera_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_camera(
    camera_id: int,
    _: User = Depends(require_roles("admin")),
    repo: CameraRepository = Depends(get_camera_repository),
    cache: RedisStore | InMemoryRedisStore = Depends(get_redis_store),
) -> None:
    """Delete a camera and cascade-remove its linked violations and video jobs (admin only)."""
    camera = repo.get_by_id(camera_id)
    if camera is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Camera {camera_id} not found",
        )
    snapshot_paths = repo.delete(camera)
    for snap in snapshot_paths:
        try:
            Path(snap).unlink(missing_ok=True)
        except OSError:
            pass
    cache.delete_prefix("violations:")
