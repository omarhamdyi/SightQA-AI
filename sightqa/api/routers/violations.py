"""Violations Inbox, QA Review, Manager Action, and Audit Export endpoints (`/api/v1/violations`)."""

from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from sightqa.api.deps import get_event_publisher, get_redis_store
from sightqa.api.routers.auth import get_current_user, require_roles
from sightqa.api.violation_schemas import (
    ViolationActionRequest,
    ViolationConfirmRequest,
    ViolationDismissRequest,
    ViolationResponse,
    ViolationStatsResponse,
)
from sightqa.db.models import User
from sightqa.db.session import get_db
from sightqa.infra.rabbitmq import EventPublisher
from sightqa.infra.redis_client import InMemoryRedisStore, RedisStore
from sightqa.repositories.violation_repository import ViolationRepository
from sightqa.services.violation_service import ViolationService

router = APIRouter(prefix="/api/v1/violations", tags=["Violations"])


def get_violation_service(
    db: Session = Depends(get_db),
    publisher: EventPublisher = Depends(get_event_publisher),
    cache: RedisStore | InMemoryRedisStore = Depends(get_redis_store),
) -> ViolationService:
    """Dependency factory returning a ViolationService wired with Redis and RabbitMQ."""
    return ViolationService(ViolationRepository(db), publisher=publisher, cache=cache)


def _org_scope(user: User) -> int | None:
    return None if user.role == "super_admin" else user.organization_id


def _ensure_violation_tenant(violation: object, user: User) -> None:
    org_id = _org_scope(user)
    if org_id is not None:
        cam = getattr(violation, "camera", None)
        if cam is None or getattr(cam, "organization_id", None) != org_id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Violation not found",
            )


@router.get("", response_model=list[ViolationResponse])
def list_violations(
    status_filter: str | None = Query(default=None, alias="status"),
    camera_id: int | None = Query(default=None),
    include_deleted_cameras: bool = Query(default=False),
    rule_type: str | None = Query(default=None),
    severity: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    service: ViolationService = Depends(get_violation_service),
    cache: RedisStore | InMemoryRedisStore = Depends(get_redis_store),
) -> list[ViolationResponse]:
    """List violations with Redis cache-aside (30s TTL) scoped by organization."""
    org_id = _org_scope(current_user)
    prefix = f"violations:org:{org_id}" if org_id is not None else "violations"
    suffix = ":all" if include_deleted_cameras else ""
    cache_key = f"{prefix}:list:{status_filter}:{camera_id}:{rule_type}:{severity}:{limit}:{offset}{suffix}"
    cached = cache.get_json(cache_key)
    if cached is not None:
        return [ViolationResponse(**row) for row in cached]

    items = service.list_violations(
        status_filter=status_filter,
        camera_id=camera_id,
        organization_id=org_id,
        include_deleted_cameras=include_deleted_cameras,
        rule_type=rule_type,
        severity=severity,
        limit=limit,
        offset=offset,
    )
    serialized = [ViolationResponse.model_validate(item).model_dump(mode="json") for item in items]
    cache.set_json(cache_key, serialized, ttl_seconds=30)
    return [ViolationResponse(**row) for row in serialized]


@router.get("/stats", response_model=ViolationStatsResponse)
def get_violation_stats(
    current_user: User = Depends(get_current_user),
    service: ViolationService = Depends(get_violation_service),
) -> ViolationStatsResponse:
    """Return aggregated compliance counts and QA confirmation rate."""
    return ViolationStatsResponse(**service.get_stats(organization_id=_org_scope(current_user)))


@router.get("/export")
def export_violations(
    export_format: Literal["json", "csv"] = Query(default="json", alias="format"),
    status_filter: str | None = Query(default=None, alias="status"),
    camera_id: int | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    service: ViolationService = Depends(get_violation_service),
) -> Response:
    """Export filtered violations as JSON or downloadable CSV."""
    items = service.list_violations(
        status_filter=status_filter,
        camera_id=camera_id,
        organization_id=_org_scope(current_user),
        limit=1000,
        offset=0,
    )
    serialized = [ViolationResponse.model_validate(item).model_dump(mode="json") for item in items]

    if export_format == "json":
        import json

        return Response(
            content=json.dumps(serialized, indent=2),
            media_type="application/json",
        )

    buf = io.StringIO()
    fieldnames = [
        "id",
        "camera_id",
        "job_id",
        "rule_type",
        "label",
        "confidence",
        "severity",
        "snapshot_path",
        "status",
        "reviewed_by",
        "staff_note",
        "manager_action",
        "created_at",
    ]
    writer = csv.DictWriter(buf, fieldnames=fieldnames)
    writer.writeheader()
    writer.writerows(serialized)
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="violations_export.csv"'},
    )


@router.get("/{violation_id}/snapshot")
def get_violation_snapshot(
    violation_id: int,
    current_user: User = Depends(get_current_user),
    service: ViolationService = Depends(get_violation_service),
) -> FileResponse:
    """Serve the annotated evidence snapshot image for a violation."""
    violation = service.get_violation(violation_id)
    _ensure_violation_tenant(violation, current_user)
    path = Path(violation.snapshot_path)
    if not path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Evidence snapshot file not found on disk",
        )
    return FileResponse(path)


@router.post("/{violation_id}/confirm", response_model=ViolationResponse)
def confirm_violation(
    violation_id: int,
    payload: ViolationConfirmRequest | None = None,
    current_user: User = Depends(require_roles("qa_reviewer", "admin", "super_admin")),
    service: ViolationService = Depends(get_violation_service),
) -> ViolationResponse:
    """Confirm a pending violation (`qa_reviewer`, `admin`, or `super_admin`)."""
    _ensure_violation_tenant(service.get_violation(violation_id), current_user)
    note = payload.staff_note if payload else None
    updated = service.confirm(violation_id, reviewer_id=current_user.id, staff_note=note)
    return ViolationResponse.model_validate(updated)


@router.post("/{violation_id}/dismiss", response_model=ViolationResponse)
def dismiss_violation(
    violation_id: int,
    payload: ViolationDismissRequest | None = None,
    current_user: User = Depends(require_roles("qa_reviewer", "admin", "super_admin")),
    service: ViolationService = Depends(get_violation_service),
) -> ViolationResponse:
    """Dismiss a pending violation as a false alarm (`qa_reviewer`, `admin`, or `super_admin`)."""
    _ensure_violation_tenant(service.get_violation(violation_id), current_user)
    note = payload.staff_note if payload else None
    updated = service.dismiss(violation_id, reviewer_id=current_user.id, staff_note=note)
    return ViolationResponse.model_validate(updated)


@router.post("/{violation_id}/action", response_model=ViolationResponse)
def log_manager_action(
    violation_id: int,
    payload: ViolationActionRequest,
    current_user: User = Depends(require_roles("branch_manager", "admin", "super_admin")),
    service: ViolationService = Depends(get_violation_service),
) -> ViolationResponse:
    """Log corrective/disciplinary action for a confirmed violation."""
    _ensure_violation_tenant(service.get_violation(violation_id), current_user)
    updated = service.log_action(violation_id, manager_action=payload.manager_action)
    return ViolationResponse.model_validate(updated)
