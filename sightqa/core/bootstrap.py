"""Startup bootstrap helpers (creates initial Super Admin from environment variables)."""

from __future__ import annotations

import logging
import os

from sqlalchemy import select
from sqlalchemy.orm import Session

from sightqa.core.security import hash_password
from sightqa.db.models import User

logger = logging.getLogger("bootstrap")


def ensure_super_admin(db: Session) -> User | None:
    """Create the platform Super Admin account from env vars if not already present."""
    email = os.getenv("SUPER_ADMIN_EMAIL", "").strip().lower()
    password = os.getenv("SUPER_ADMIN_PASSWORD", "").strip()
    if not email or not password:
        return None

    existing = db.scalar(select(User).where(User.email == email))
    if existing is not None:
        if existing.role != "super_admin":
            existing.role = "super_admin"
            existing.organization_id = None
            db.add(existing)
            db.commit()
            db.refresh(existing)
        return existing

    owner = User(
        full_name="Platform Owner",
        email=email,
        hashed_password=hash_password(password),
        role="super_admin",
        organization_id=None,
    )
    db.add(owner)
    db.commit()
    db.refresh(owner)
    logger.info("Bootstrapped Super Admin account email=%s", email)
    return owner
