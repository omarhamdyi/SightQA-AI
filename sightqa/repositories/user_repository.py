"""SQLAlchemy repository for User account persistence."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from sightqa.db.models import User


class UserRepository:
    """Encapsulates all database queries for the `users` table."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def get_by_id(self, user_id: int) -> User | None:
        """Fetch a user by primary key."""
        return self._db.get(User, user_id)

    def get_by_email(self, email: str) -> User | None:
        """Fetch a user by normalized lowercase email."""
        stmt = select(User).where(User.email == email.lower())
        return self._db.scalar(stmt)

    def create(
        self,
        *,
        full_name: str,
        email: str,
        hashed_password: str,
        role: str = "user",
    ) -> User:
        """Persist and return a new User record."""
        user = User(
            full_name=full_name,
            email=email.lower(),
            hashed_password=hashed_password,
            role=role,
        )
        self._db.add(user)
        self._db.commit()
        self._db.refresh(user)
        return user

    def update_profile(self, user: User, *, full_name: str) -> User:
        """Update and persist the user's profile name."""
        user.full_name = full_name
        self._db.add(user)
        self._db.commit()
        self._db.refresh(user)
        return user

    def update_password(self, user: User, *, hashed_password: str) -> User:
        """Update and persist the user's hashed password."""
        user.hashed_password = hashed_password
        self._db.add(user)
        self._db.commit()
        self._db.refresh(user)
        return user
