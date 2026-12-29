"""REST endpoints for `/api/v1/jobs` with JWT authentication and ownership authorization."""

from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from sightqa.api.deps import get_event_publisher
from sightqa.api.routers.auth import get_current_user
from sightqa.api.schemas import (
    JobCreate,
    JobListResponse,
    JobResponse,
    JobStatus,
    JobUpdate,
)
from sightqa.db.models import Detection, User
from sightqa.db.session import get_db
from sightqa.infra.rabbitmq import EventPublisher
from sightqa.pipeline.postprocessor import VEHICLE_LABELS
from sightqa.pipeline.runner import DEFAULT_STORAGE_DIR
from sightqa.repositories.job_repository import JobRepository
from sightqa.services.job_service import (
    InvalidVideoFileError,
    JobAccessDeniedError,
    JobNotFoundError,
    JobService,
)

router = APIRouter(prefix="/api/v1/jobs", tags=["Jobs"])


def get_job_service(db: Session = Depends(get_db)) -> JobService:
    """Dependency factory wiring JobRepository into JobService."""
    return JobService(repository=JobRepository(db))


def _is_admin(user: User) -> bool:
    return user.role in {"admin", "super_admin"}


def _handle_job_error(exc: Exception) -> HTTPException:
    if isinstance(exc, JobNotFoundError):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    if isinstance(exc, JobAccessDeniedError):
        return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.post("", response_model=JobResponse, status_code=status.HTTP_201_CREATED)
def create_job(
    payload: JobCreate,
    current_user: User = Depends(get_current_user),
    service: JobService = Depends(get_job_service),
) -> JobResponse:
    """Create a new video analysis job owned by the authenticated user."""
    job = service.create_job(payload, owner_id=current_user.id)
    return JobResponse.model_validate(job)


@router.post("/upload", response_model=JobResponse, status_code=status.HTTP_202_ACCEPTED)
def upload_job_video(
    title: str = Form(..., min_length=3, max_length=120),
    description: str | None = Form(default=None, max_length=500),
    camera_id: int | None = Form(default=None),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    service: JobService = Depends(get_job_service),
    publisher: EventPublisher = Depends(get_event_publisher),
) -> JobResponse:
    """Upload a video file (MP4/AVI/MOV/MKV), enqueue it on RabbitMQ, and return 202 Accepted."""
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
            owner_id=current_user.id,
        )
    except InvalidVideoFileError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    if camera_id is not None:
        job.camera_id = camera_id
        db.add(job)
        db.commit()
        db.refresh(job)
    publisher.publish_video_job(
        {
            "job_id": job.id,
            "camera_id": job.camera_id,
            "video_path": job.video_source,
        }
    )
    return JobResponse.model_validate(job)


@router.get("", response_model=JobListResponse)
def list_jobs(
    limit: int = Query(default=10, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    job_status: JobStatus | None = Query(default=None, alias="status"),
    sort: Literal["asc", "desc"] = Query(default="desc"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    service: JobService = Depends(get_job_service),
) -> JobListResponse:
    """List video analysis jobs scoped by organization (or owner for standalone users)."""
    if current_user.role == "super_admin":
        return service.list_jobs(
            limit=limit,
            offset=offset,
            job_status=job_status,
            sort=sort,
            owner_id=None,
        )
    if current_user.organization_id is not None:
        from sightqa.db.models import Job

        filters = [User.organization_id == current_user.organization_id]
        if job_status is not None:
            filters.append(Job.status == job_status.value)
        order_col = Job.created_at.desc() if sort == "desc" else Job.created_at.asc()
        stmt = (
            select(Job)
            .join(User, Job.owner_id == User.id)
            .where(*filters)
            .order_by(order_col)
        )
        all_items = list(db.scalars(stmt).all())
        page = all_items[offset : offset + limit]
        return JobListResponse(
            total=len(all_items),
            limit=limit,
            offset=offset,
            items=[JobResponse.model_validate(j) for j in page],
        )
    owner_filter = None if _is_admin(current_user) else current_user.id
    return service.list_jobs(
        limit=limit,
        offset=offset,
        job_status=job_status,
        sort=sort,
        owner_id=owner_filter,
    )


@router.get("/{job_id}", response_model=JobResponse)
def get_job(
    job_id: int,
    current_user: User = Depends(get_current_user),
    service: JobService = Depends(get_job_service),
) -> JobResponse:
    """Retrieve a single job by ID (must be owner or admin)."""
    try:
        job = service.get_job(job_id, requester_id=current_user.id, is_admin=_is_admin(current_user))
    except (JobNotFoundError, JobAccessDeniedError) as exc:
        raise _handle_job_error(exc) from exc
    return JobResponse.model_validate(job)


@router.patch("/{job_id}", response_model=JobResponse)
def update_job(
    job_id: int,
    payload: JobUpdate,
    current_user: User = Depends(get_current_user),
    service: JobService = Depends(get_job_service),
) -> JobResponse:
    """Partially update an existing job (must be owner or admin)."""
    try:
        job = service.update_job(
            job_id,
            payload,
            requester_id=current_user.id,
            is_admin=_is_admin(current_user),
        )
    except (JobNotFoundError, JobAccessDeniedError) as exc:
        raise _handle_job_error(exc) from exc
    return JobResponse.model_validate(job)


@router.delete("/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_job(
    job_id: int,
    current_user: User = Depends(get_current_user),
    service: JobService = Depends(get_job_service),
) -> None:
    """Delete a job by ID (must be owner or admin)."""
    try:
        service.delete_job(job_id, requester_id=current_user.id, is_admin=_is_admin(current_user))
    except (JobNotFoundError, JobAccessDeniedError) as exc:
        raise _handle_job_error(exc) from exc


@router.get("/{job_id}/results")
def get_job_results(
    job_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    service: JobService = Depends(get_job_service),
) -> dict[str, object]:
    """Return rich per-video analytics: counts, class breakdown, timeline, and detections."""
    try:
        job = service.get_job(job_id, requester_id=current_user.id, is_admin=_is_admin(current_user))
    except (JobNotFoundError, JobAccessDeniedError) as exc:
        raise _handle_job_error(exc) from exc

    dets = list(
        db.scalars(
            select(Detection)
            .where(Detection.job_id == job_id)
            .order_by(Detection.frame_number.asc(), Detection.confidence.desc())
        ).all()
    )
    vehicles = sum(1 for d in dets if d.label in VEHICLE_LABELS)
    people = sum(1 for d in dets if d.label == "person")
    avg_confidence = round(sum(d.confidence for d in dets) / len(dets), 4) if dets else 0.0
    counts_by_label = dict(Counter(d.label for d in dets).most_common())

    frame_buckets: dict[int, dict[str, int]] = defaultdict(lambda: {"vehicles": 0, "people": 0, "total": 0})
    for d in dets:
        bucket = frame_buckets[d.frame_number]
        bucket["total"] += 1
        if d.label in VEHICLE_LABELS:
            bucket["vehicles"] += 1
        elif d.label == "person":
            bucket["people"] += 1

    timeline = [
        {"frame": frame_no, **counts}
        for frame_no, counts in sorted(frame_buckets.items())
    ]

    detection_items = [
        {
            "frame_number": d.frame_number,
            "label": d.label,
            "confidence": round(d.confidence, 4),
            "bbox": {"x": d.bbox_x, "y": d.bbox_y, "w": d.bbox_w, "h": d.bbox_h},
        }
        for d in dets[:100]
    ]

    return {
        "job_id": job.id,
        "title": job.title,
        "video_source": job.video_source,
        "description": job.description,
        "status": job.status,
        "created_at": job.created_at.isoformat(),
        "vehicles": vehicles,
        "people": people,
        "total_detections": len(dets),
        "avg_confidence": avg_confidence,
        "counts_by_label": counts_by_label,
        "timeline": timeline,
        "detections": detection_items,
    }


@router.get("/{job_id}/report/{fmt}")
def download_job_report(
    job_id: int,
    fmt: Literal["json", "csv"],
    current_user: User = Depends(get_current_user),
    service: JobService = Depends(get_job_service),
) -> FileResponse:
    """Download the generated JSON or CSV report for a completed job (owner or admin only)."""
    try:
        service.get_job(job_id, requester_id=current_user.id, is_admin=_is_admin(current_user))
    except (JobNotFoundError, JobAccessDeniedError) as exc:
        raise _handle_job_error(exc) from exc

    matches = sorted(DEFAULT_STORAGE_DIR.glob(f"*/*/*/job_{job_id}_report.{fmt}"), reverse=True)
    if not matches:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No {fmt.upper()} report found for job_id={job_id}",
        )
    report_path: Path = matches[0]
    media_type = "application/json" if fmt == "json" else "text/csv"
    return FileResponse(report_path, media_type=media_type, filename=report_path.name)
