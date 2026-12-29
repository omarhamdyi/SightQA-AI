"""SQLAlchemy repository for kitchen `cameras` persistence."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from sightqa.db.models import Camera


class CameraRepository:
    """Encapsulates all database queries for the `cameras` table."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def create(
        self,
        *,
        name: str,
        branch_name: str,
        rtsp_url: str,
        alert_channel: str | None = None,
        rules_enabled: list[str],
        is_active: bool,
        shadow_mode: bool,
    ) -> Camera:
        """Persist and return a new Camera record."""
        camera = Camera(
            name=name,
            branch_name=branch_name,
            rtsp_url=rtsp_url,
            alert_channel=alert_channel,
            rules_enabled=rules_enabled,
            is_active=is_active,
            shadow_mode=shadow_mode,
        )
        self._db.add(camera)
        self._db.commit()
        self._db.refresh(camera)
        return camera

    def get_by_id(self, camera_id: int) -> Camera | None:
        """Fetch a camera by primary key."""
        return self._db.get(Camera, camera_id)

    def list_all(self, *, active_only: bool | None = None) -> list[Camera]:
        """List cameras ordered by id, optionally filtering by `is_active`."""
        stmt = select(Camera).order_by(Camera.id.asc())
        if active_only is not None:
            stmt = stmt.where(Camera.is_active == active_only)
        return list(self._db.scalars(stmt).all())

    def update(self, camera: Camera, **fields: object) -> Camera:
        """Apply partial updates to a Camera record and commit."""
        for key, value in fields.items():
            if value is not None:
                setattr(camera, key, value)
        self._db.add(camera)
        self._db.commit()
        self._db.refresh(camera)
        return camera

    def delete(self, camera: Camera) -> list[str]:
        """Delete a camera along with its linked jobs and violations; return snapshot paths."""
        snapshot_paths = [v.snapshot_path for v in camera.violations if v.snapshot_path]
        for job in list(camera.jobs):
            self._db.delete(job)
        self._db.delete(camera)
        self._db.commit()
        return snapshot_paths
