"""SQLAlchemy repository for Job persistence operations."""

from __future__ import annotations

from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from visionflow.db.models import Job


class JobRepository:
    """Encapsulates all database queries for the `jobs` table."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def create(
        self,
        *,
        title: str,
        video_source: str,
        description: str | None,
        status: str,
        owner_id: int | None = None,
    ) -> Job:
        """Persist and return a new Job record."""
        job = Job(
            owner_id=owner_id,
            title=title,
            video_source=video_source,
            description=description,
            status=status,
        )
        self._db.add(job)
        self._db.commit()
        self._db.refresh(job)
        return job

    def get_by_id(self, job_id: int) -> Job | None:
        """Fetch a single Job by primary key."""
        return self._db.get(Job, job_id)

    def list_jobs(
        self,
        *,
        limit: int,
        offset: int,
        status: str | None = None,
        owner_id: int | None = None,
        sort: Literal["asc", "desc"] = "desc",
    ) -> tuple[int, list[Job]]:
        """Return (total_count, page_items) with optional status/owner filtering and sorting."""
        filters = []
        if status is not None:
            filters.append(Job.status == status)
        if owner_id is not None:
            filters.append(Job.owner_id == owner_id)

        total = self._db.scalar(select(func.count(Job.id)).where(*filters)) or 0

        order_col = Job.created_at.desc() if sort == "desc" else Job.created_at.asc()
        stmt = select(Job).where(*filters).order_by(order_col).offset(offset).limit(limit)
        items = list(self._db.scalars(stmt).all())
        return total, items

    def update(self, job: Job, updates: dict[str, object]) -> Job:
        """Apply field updates to an existing Job and commit."""
        for field, value in updates.items():
            setattr(job, field, value)
        self._db.commit()
        self._db.refresh(job)
        return job

    def delete(self, job: Job) -> None:
        """Delete a Job record from the database."""
        self._db.delete(job)
        self._db.commit()
