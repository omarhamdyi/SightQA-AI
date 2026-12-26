"""Business logic layer for managing video analysis jobs, ownership, and file uploads."""

from __future__ import annotations

import logging
import shutil
from pathlib import Path
from typing import BinaryIO, Literal
from uuid import uuid4

from visionflow.api.schemas import JobCreate, JobListResponse, JobResponse, JobStatus, JobUpdate
from visionflow.db.models import Job
from visionflow.repositories.job_repository import JobRepository

logger = logging.getLogger("api")

ALLOWED_VIDEO_EXTENSIONS = {".mp4", ".avi", ".mov", ".mkv"}
DEFAULT_UPLOAD_DIR = Path("uploads")


class JobNotFoundError(Exception):
    """Raised when a requested job ID does not exist."""


class JobAccessDeniedError(Exception):
    """Raised when an authenticated user attempts to access another user's job."""


class InvalidVideoFileError(Exception):
    """Raised when an uploaded file has an unsupported video extension."""


class JobService:
    """Coordinates validation, authorization, file storage, logging, and repository calls."""

    def __init__(self, repository: JobRepository, upload_dir: Path = DEFAULT_UPLOAD_DIR) -> None:
        self._repo = repository
        self._upload_dir = upload_dir

    def create_job(self, payload: JobCreate, *, owner_id: int | None = None) -> Job:
        """Create a new job from a JSON payload (URL, RTSP, or local path)."""
        job = self._repo.create(
            owner_id=owner_id,
            title=payload.title,
            video_source=payload.video_source,
            description=payload.description,
            status=JobStatus.PENDING.value,
        )
        logger.info("Created job id=%s owner_id=%s title=%r", job.id, owner_id, job.title)
        return job

    def create_job_from_upload(
        self,
        *,
        title: str,
        filename: str,
        file_obj: BinaryIO,
        description: str | None = None,
        owner_id: int | None = None,
    ) -> Job:
        """Save an uploaded video file to disk and create a pending Job record."""
        suffix = Path(filename).suffix.lower()
        if suffix not in ALLOWED_VIDEO_EXTENSIONS:
            allowed = ", ".join(sorted(ALLOWED_VIDEO_EXTENSIONS))
            raise InvalidVideoFileError(f"Unsupported video format '{suffix}'. Allowed: {allowed}")

        self._upload_dir.mkdir(parents=True, exist_ok=True)
        safe_name = f"{uuid4().hex[:12]}_{Path(filename).name}"
        saved_path = self._upload_dir / safe_name

        with saved_path.open("wb") as out_file:
            shutil.copyfileobj(file_obj, out_file)

        job = self._repo.create(
            owner_id=owner_id,
            title=title,
            video_source=str(saved_path),
            description=description,
            status=JobStatus.PENDING.value,
        )
        logger.info("Uploaded video and created job id=%s owner_id=%s path=%s", job.id, owner_id, saved_path)
        return job

    def list_jobs(
        self,
        *,
        limit: int,
        offset: int,
        job_status: JobStatus | None,
        sort: Literal["asc", "desc"],
        owner_id: int | None = None,
    ) -> JobListResponse:
        """List jobs with pagination, optional status/owner filter, and sorting."""
        status_value = job_status.value if job_status is not None else None
        total, items = self._repo.list_jobs(
            limit=limit,
            offset=offset,
            status=status_value,
            owner_id=owner_id,
            sort=sort,
        )
        return JobListResponse(
            total=total,
            limit=limit,
            offset=offset,
            items=[JobResponse.model_validate(item) for item in items],
        )

    def get_job(
        self,
        job_id: int,
        *,
        requester_id: int | None = None,
        is_admin: bool = False,
    ) -> Job:
        """Retrieve a job by ID and enforce owner-level authorization."""
        job = self._repo.get_by_id(job_id)
        if job is None:
            logger.warning("Job not found id=%s", job_id)
            raise JobNotFoundError(f"Job with id={job_id} not found")
        if requester_id is not None and not is_admin and job.owner_id != requester_id:
            logger.warning("Access denied user_id=%s tried to access job_id=%s", requester_id, job_id)
            raise JobAccessDeniedError("You do not have permission to access this video")
        return job

    def update_job(
        self,
        job_id: int,
        payload: JobUpdate,
        *,
        requester_id: int | None = None,
        is_admin: bool = False,
    ) -> Job:
        """Partially update an existing job after verifying ownership."""
        job = self.get_job(job_id, requester_id=requester_id, is_admin=is_admin)
        updates = payload.model_dump(exclude_unset=True)
        if "status" in updates and isinstance(updates["status"], JobStatus):
            updates["status"] = updates["status"].value

        updated = self._repo.update(job, updates)
        logger.info("Updated job id=%s fields=%s", updated.id, list(updates.keys()))
        return updated

    def delete_job(
        self,
        job_id: int,
        *,
        requester_id: int | None = None,
        is_admin: bool = False,
    ) -> None:
        """Delete an existing job after verifying ownership."""
        job = self.get_job(job_id, requester_id=requester_id, is_admin=is_admin)
        self._repo.delete(job)
        logger.info("Deleted job id=%s", job_id)
