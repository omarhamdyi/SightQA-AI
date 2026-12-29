"""Organization Team Management endpoints (`/api/v1/team`) for Org Admins."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.orm import Session

from sightqa.api.auth_schemas import UserResponse
from sightqa.api.routers.auth import _serialize_user, require_roles
from sightqa.core.security import hash_password
from sightqa.db.models import User
from sightqa.db.session import get_db
from sightqa.repositories.user_repository import UserRepository

router = APIRouter(prefix="/api/v1/team", tags=["Team Management"])


class TeamMemberCreate(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=100)
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=72)
    role: Literal["qa_reviewer", "admin"] = "qa_reviewer"


def _get_user_repo(db: Session = Depends(get_db)) -> UserRepository:
    return UserRepository(db)


@router.get("/members", response_model=list[UserResponse])
def list_team_members(
    current_user: User = Depends(require_roles("admin", "super_admin")),
    repo: UserRepository = Depends(_get_user_repo),
) -> list[UserResponse]:
    """List all members inside the current admin's organization."""
    if current_user.organization_id is None:
        return []
    members = repo.list_by_organization(current_user.organization_id)
    return [_serialize_user(m) for m in members]


@router.post("/members", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def add_team_member(
    payload: TeamMemberCreate,
    current_user: User = Depends(require_roles("admin", "super_admin")),
    repo: UserRepository = Depends(_get_user_repo),
) -> UserResponse:
    """Create a new QA Reviewer (or Org Admin) inside the current admin's organization."""
    if current_user.organization_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Account is not attached to an organization",
        )
    if repo.get_by_email(str(payload.email)) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists",
        )
    member = repo.create(
        full_name=payload.full_name.strip(),
        email=str(payload.email).lower(),
        hashed_password=hash_password(payload.password),
        role=payload.role,
        organization_id=current_user.organization_id,
    )
    return _serialize_user(member)


@router.delete("/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_team_member(
    user_id: int,
    current_user: User = Depends(require_roles("admin", "super_admin")),
    repo: UserRepository = Depends(_get_user_repo),
) -> None:
    """Remove a team member from the current admin's organization."""
    if user_id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You cannot remove your own account",
        )
    member = repo.get_by_id(user_id)
    if member is None or member.organization_id != current_user.organization_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Team member not found in your organization",
        )
    repo.delete(member)
