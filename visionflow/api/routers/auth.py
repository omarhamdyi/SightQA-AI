"""Authentication endpoints (`/api/v1/auth`) and `get_current_user` dependency."""

from __future__ import annotations

import logging
from collections.abc import Callable

import jwt
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from visionflow.api.auth_schemas import TokenResponse, UserLogin, UserRegister, UserResponse
from visionflow.core.security import create_access_token, decode_access_token, hash_password, verify_password
from visionflow.db.models import User
from visionflow.db.session import get_db
from visionflow.repositories.user_repository import UserRepository

logger = logging.getLogger("auth")
router = APIRouter(prefix="/api/v1/auth", tags=["Authentication"])
bearer_scheme = HTTPBearer(auto_error=False)


def get_user_repository(db: Session = Depends(get_db)) -> UserRepository:
    """Dependency factory returning a UserRepository."""
    return UserRepository(db)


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
    repo: UserRepository = Depends(get_user_repository),
) -> TokenResponse:
    """Create a new user account with a bcrypt-hashed password and return a JWT token."""
    existing = repo.get_by_email(payload.email)
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists",
        )

    user = repo.create(
        full_name=payload.full_name.strip(),
        email=str(payload.email).lower(),
        hashed_password=hash_password(payload.password),
    )
    token = create_access_token(subject=str(user.id))
    logger.info("Registered user id=%s email=%s", user.id, user.email)
    return TokenResponse(access_token=token, user=UserResponse.model_validate(user))


@router.post("/login", response_model=TokenResponse)
def login(
    payload: UserLogin,
    repo: UserRepository = Depends(get_user_repository),
) -> TokenResponse:
    """Authenticate an existing user and return a signed JWT access token."""
    user = repo.get_by_email(str(payload.email))
    if user is None or not verify_password(payload.password, user.hashed_password):
        logger.warning("Failed login attempt for email=%s", payload.email)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
        )

    token = create_access_token(subject=str(user.id))
    logger.info("User logged in id=%s", user.id)
    return TokenResponse(access_token=token, user=UserResponse.model_validate(user))


@router.get("/me", response_model=UserResponse)
def get_me(current_user: User = Depends(get_current_user)) -> UserResponse:
    """Return the currently authenticated user's profile."""
    return UserResponse.model_validate(current_user)
