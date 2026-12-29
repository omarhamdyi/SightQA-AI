"""Authentication endpoints (`/api/v1/auth`) and `get_current_user` dependency."""

from __future__ import annotations

import logging
from collections.abc import Callable

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from sightqa.api.auth_schemas import (
    PasswordChangeRequest,
    TokenResponse,
    UserLogin,
    UserProfileUpdate,
    UserRegister,
    UserResponse,
)
from sightqa.api.deps import get_redis_store
from sightqa.core.security import create_access_token, decode_access_token, hash_password, verify_password
from sightqa.db.models import Organization, User
from sightqa.db.session import get_db
from sightqa.infra.redis_client import InMemoryRedisStore, RedisStore
from sightqa.repositories.user_repository import UserRepository

logger = logging.getLogger("auth")
router = APIRouter(prefix="/api/v1/auth", tags=["Authentication"])
bearer_scheme = HTTPBearer(auto_error=False)


def get_user_repository(db: Session = Depends(get_db)) -> UserRepository:
    """Dependency factory returning a UserRepository."""
    return UserRepository(db)


def _serialize_user(user: User) -> UserResponse:
    return UserResponse(
        id=user.id,
        full_name=user.full_name,
        email=user.email,
        role=user.role,
        organization_id=user.organization_id,
        organization_name=user.organization.name if user.organization else None,
        created_at=user.created_at,
    )


def _ensure_org_active(user: User) -> None:
    if user.role != "super_admin" and user.organization is not None and not user.organization.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization is suspended. Contact platform support.",
        )


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    repo: UserRepository = Depends(get_user_repository),
) -> User:
    """Extract and validate the Bearer JWT token and return the authenticated User."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        payload = decode_access_token(credentials.credentials)
        user_id = int(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    user = repo.get_by_id(user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Account no longer exists",
            headers={"WWW-Authenticate": "Bearer"},
        )
    _ensure_org_active(user)
    return user


def require_roles(*allowed_roles: str) -> Callable[..., User]:
    """Return a FastAPI dependency enforcing that `current_user.role` is in `allowed_roles`."""
    allowed = set(allowed_roles)

    def _role_guard(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Requires one of roles: {', '.join(sorted(allowed))}",
            )
        return current_user

    return _role_guard


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def register(
    payload: UserRegister,
    db: Session = Depends(get_db),
    repo: UserRepository = Depends(get_user_repository),
) -> TokenResponse:
    """Create a new user account (or self-serve Organization + Admin) and return a JWT token."""
    existing = repo.get_by_email(payload.email)
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists",
        )

    organization_id: int | None = None
    assigned_role = payload.role
    if payload.organization_name and payload.organization_name.strip():
        org = Organization(name=payload.organization_name.strip(), is_active=True)
        db.add(org)
        db.commit()
        db.refresh(org)
        organization_id = org.id
        assigned_role = "admin"

    user = repo.create(
        full_name=payload.full_name.strip(),
        email=str(payload.email).lower(),
        hashed_password=hash_password(payload.password),
        role=assigned_role,
        organization_id=organization_id,
    )
    token = create_access_token(subject=str(user.id))
    logger.info("Registered user id=%s email=%s org_id=%s", user.id, user.email, organization_id)
    return TokenResponse(access_token=token, user=_serialize_user(user))


@router.post("/login", response_model=TokenResponse)
def login(
    request: Request,
    payload: UserLogin,
    repo: UserRepository = Depends(get_user_repository),
    redis_store: RedisStore | InMemoryRedisStore = Depends(get_redis_store),
) -> TokenResponse:
    """Authenticate an existing user (rate-limited via Redis) and return a JWT token."""
    client_ip = (
        request.headers.get("x-real-ip")
        or (request.client.host if request.client else None)
        or "unknown"
    )
    if not redis_store.check_rate_limit(f"ratelimit:login:{client_ip}", limit=10, window_seconds=60):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login attempts. Please try again later.",
        )

    user = repo.get_by_email(str(payload.email))
    if user is None or not verify_password(payload.password, user.hashed_password):
        logger.warning("Failed login attempt for email=%s", payload.email)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
        )

    _ensure_org_active(user)
    token = create_access_token(subject=str(user.id))
    logger.info("User logged in id=%s", user.id)
    return TokenResponse(access_token=token, user=_serialize_user(user))


@router.get("/me", response_model=UserResponse)
def get_me(current_user: User = Depends(get_current_user)) -> UserResponse:
    """Return the currently authenticated user's profile."""
    return _serialize_user(current_user)


@router.patch("/me", response_model=UserResponse)
def update_me(
    payload: UserProfileUpdate,
    current_user: User = Depends(get_current_user),
    repo: UserRepository = Depends(get_user_repository),
) -> UserResponse:
    """Update the currently authenticated user's profile name."""
    updated = repo.update_profile(current_user, full_name=payload.full_name.strip())
    return _serialize_user(updated)


@router.post("/change-password")
def change_password(
    payload: PasswordChangeRequest,
    current_user: User = Depends(get_current_user),
    repo: UserRepository = Depends(get_user_repository),
) -> dict[str, str]:
    """Verify current password and update to a new bcrypt-hashed password."""
    if not verify_password(payload.current_password, current_user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect",
        )
    repo.update_password(current_user, hashed_password=hash_password(payload.new_password))
    return {"status": "password_updated"}
