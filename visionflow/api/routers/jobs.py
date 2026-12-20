"""REST endpoints for `/api/v1/jobs`."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from sqlalchemy.orm import Session

from visionflow.api.schemas import (
    JobCreate,
    JobListResponse,
    JobResponse,
    JobStatus,
    JobUpdate,
)
from visionflow.db.session import get_db
from visionflow.repositories.job_repository import JobRepository
from visionflow.services.job_service import InvalidVideoFileError, JobNotFoundError, JobService

router = APIRouter(prefix="/api/v1/jobs", tags=["Jobs"])


def get_job_service(db: Session = Depends(get_db)) -> JobService:
    """Dependency factory wiring JobRepository into JobService."""
    return JobService(repository=JobRepository(db))


@router.post("", response_model=JobResponse, status_code=status.HTTP_201_CREATED)
def create_job(
    payload: JobCreate,
    service: JobService = Depends(get_job_service),
) -> JobResponse:
    """Create a new video analysis job from a URL, RTSP link, or local path."""
    job = service.create_job(payload)
    return JobResponse.model_validate(job)


@router.post("/upload", response_model=JobResponse, status_code=status.HTTP_201_CREATED)
def upload_job_video(
    title: str = Form(..., min_length=3, max_length=120),
    description: str | None = Form(default=None, max_length=500),
    file: UploadFile = File(...),
    service: JobService = Depends(get_job_service),
) -> JobResponse:
    """Upload a video file (MP4/AVI/MOV/MKV) and create a new analysis job."""
    if not file.filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file must have a filename",
        )
    try:
        job = service.create_job_from_upload(
            title=title,
            filename=file.filename,
            file_obj=file.file,
            description=description,
        )
    except InvalidVideoFileError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return JobResponse.model_validate(job)


@router.get("", response_model=JobListResponse)
def list_jobs(
    limit: int = Query(default=10, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    job_status: JobStatus | None = Query(default=None, alias="status"),
    sort: Literal["asc", "desc"] = Query(default="desc"),
    service: JobService = Depends(get_job_service),
) -> JobListResponse:
    """List video analysis jobs with pagination, status filtering, and sorting."""
    return service.list_jobs(limit=limit, offset=offset, job_status=job_status, sort=sort)


@router.get("/{job_id}", response_model=JobResponse)
def get_job(
    job_id: int,
    service: JobService = Depends(get_job_service),
) -> JobResponse:
    """Retrieve a single job by ID."""
    try:
        job = service.get_job(job_id)
    except JobNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return JobResponse.model_validate(job)


@router.patch("/{job_id}", response_model=JobResponse)
def update_job(
    job_id: int,
    payload: JobUpdate,
    service: JobService = Depends(get_job_service),
) -> JobResponse:
    """Partially update an existing job."""
    try:
        job = service.update_job(job_id, payload)
    except JobNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return JobResponse.model_validate(job)


@router.delete("/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_job(
    job_id: int,
    service: JobService = Depends(get_job_service),
) -> None:
    """Delete a job by ID."""
    try:
        service.delete_job(job_id)
    except JobNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
