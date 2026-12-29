"""Pydantic schemas for authentication requests and responses."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class UserRegister(BaseModel):
    """Payload for registering a new user account (or self-serve organization)."""

    full_name: str = Field(..., min_length=2, max_length=100, examples=["Omar Hamdy"])
    email: EmailStr = Field(..., examples=["omar@sightqa.ai"])
    password: str = Field(..., min_length=8, max_length=72)
    organization_name: str | None = Field(default=None, min_length=2, max_length=120)
    role: Literal["admin", "qa_reviewer", "branch_manager", "user"] = "user"


class UserLogin(BaseModel):
    """Payload for logging in with email and password."""

    email: EmailStr = Field(..., examples=["omar@sightqa.ai"])
    password: str = Field(..., min_length=1, max_length=72)


class UserResponse(BaseModel):
    """Public representation of a user account (never exposes password hash)."""

    id: int
    full_name: str
    email: str
    role: str = "user"
    organization_id: int | None = None
    organization_name: str | None = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class TokenResponse(BaseModel):
    """JWT access token response paired with the authenticated user profile."""

    access_token: str
    token_type: str = "bearer"
    user: UserResponse


class UserProfileUpdate(BaseModel):
    """Payload for updating the authenticated user's profile."""

    full_name: str = Field(..., min_length=2, max_length=100)


class PasswordChangeRequest(BaseModel):
    """Payload for changing the authenticated user's password."""

    current_password: str = Field(..., min_length=1, max_length=72)
    new_password: str = Field(..., min_length=8, max_length=72)
