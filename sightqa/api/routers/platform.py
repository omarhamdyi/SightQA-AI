"""Platform Super Admin endpoints (`/api/v1/platform`) for managing tenant organizations."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from sightqa.api.deps import get_redis_store
from sightqa.api.routers.auth import require_roles
from sightqa.core.security import hash_password
from sightqa.db.models import Camera, Organization, User, Violation
from sightqa.db.session import get_db
from sightqa.infra.redis_client import InMemoryRedisStore, RedisStore

router = APIRouter(prefix="/api/v1/platform", tags=["Platform Admin"])


class OrganizationSummary(BaseModel):
    id: int
    name: str
    is_active: bool
    user_count: int
    camera_count: int
    violation_count: int
    created_at: datetime


class OrganizationProvisionRequest(BaseModel):
    organization_name: str = Field(..., min_length=2, max_length=120)
    admin_name: str = Field(..., min_length=2, max_length=100)
    admin_email: EmailStr
    admin_password: str = Field(..., min_length=8, max_length=72)


class OrganizationUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    is_active: bool | None = None


def _summarize(db: Session, org: Organization) -> OrganizationSummary:
    user_count = int(
        db.scalar(select(func.count(User.id)).where(User.organization_id == org.id)) or 0
    )
    camera_count = int(
        db.scalar(select(func.count(Camera.id)).where(Camera.organization_id == org.id)) or 0
    )
    violation_count = int(
        db.scalar(
            select(func.count(Violation.id))
            .join(Camera, Violation.camera_id == Camera.id)
            .where(Camera.organization_id == org.id)
        )
        or 0
    )
    return OrganizationSummary(
        id=org.id,
        name=org.name,
        is_active=org.is_active,
        user_count=user_count,
        camera_count=camera_count,
        violation_count=violation_count,
        created_at=org.created_at,
    )


@router.get("/organizations", response_model=list[OrganizationSummary])
def list_organizations(
    _: User = Depends(require_roles("super_admin")),
    db: Session = Depends(get_db),
) -> list[OrganizationSummary]:
    """List all tenant organizations with usage counts (Super Admin only)."""
    orgs = list(db.scalars(select(Organization).order_by(Organization.id.asc())).all())
    return [_summarize(db, org) for org in orgs]


@router.post("/organizations", response_model=OrganizationSummary, status_code=status.HTTP_201_CREATED)
def provision_organization(
    payload: OrganizationProvisionRequest,
    _: User = Depends(require_roles("super_admin")),
    db: Session = Depends(get_db),
) -> OrganizationSummary:
    """Provision a new tenant Organization along with its initial Org Admin account."""
    existing = db.scalar(select(User).where(User.email == str(payload.admin_email).lower()))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this admin email already exists",
        )

    org = Organization(name=payload.organization_name.strip(), is_active=True)
    db.add(org)
    db.flush()

    admin_user = User(
        organization_id=org.id,
        full_name=payload.admin_name.strip(),
        email=str(payload.admin_email).lower(),
        hashed_password=hash_password(payload.admin_password),
        role="admin",
    )
    db.add(admin_user)
    db.commit()
    db.refresh(org)
    return _summarize(db, org)


@router.patch("/organizations/{org_id}", response_model=OrganizationSummary)
def update_organization(
    org_id: int,
    payload: OrganizationUpdateRequest,
    _: User = Depends(require_roles("super_admin")),
    db: Session = Depends(get_db),
) -> OrganizationSummary:
    """Suspend, activate, or rename a tenant organization (Super Admin only)."""
    org = db.get(Organization, org_id)
    if org is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organization not found")
    if payload.name is not None:
        org.name = payload.name.strip()
    if payload.is_active is not None:
        org.is_active = payload.is_active
    db.add(org)
    db.commit()
    db.refresh(org)
    return _summarize(db, org)


@router.delete("/organizations/{org_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_organization(
    org_id: int,
    _: User = Depends(require_roles("super_admin")),
    db: Session = Depends(get_db),
    cache: RedisStore | InMemoryRedisStore = Depends(get_redis_store),
) -> None:
    """Delete an organization along with its users, cameras, jobs, and violations."""
    org = db.get(Organization, org_id)
    if org is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organization not found")

    snapshots: list[str] = []
    for cam in list(org.cameras):
        snapshots.extend(v.snapshot_path for v in cam.violations if v.snapshot_path)
        for job in list(cam.jobs):
            db.delete(job)
    for user in list(org.users):
        db.delete(user)
    db.delete(org)
    db.commit()

    for snap in snapshots:
        try:
            Path(snap).unlink(missing_ok=True)
        except OSError:
            pass
    cache.delete_prefix("violations:")
