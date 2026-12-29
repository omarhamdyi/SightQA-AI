"""SQLAlchemy repository for `violations` persistence and audit queries."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from sightqa.db.models import Camera, Violation


class ViolationRepository:
    """Encapsulates all database queries for the `violations` table."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def create(
        self,
        *,
        camera_id: int,
        job_id: int | None,
        rule_type: str,
        label: str,
        confidence: float,
        severity: str,
        snapshot_path: str,
        status: str = "pending_review",
    ) -> Violation:
        """Persist and return a new Violation record."""
        violation = Violation(
            camera_id=camera_id,
            job_id=job_id,
            rule_type=rule_type,
            label=label,
            confidence=confidence,
            severity=severity,
            snapshot_path=snapshot_path,
            status=status,
        )
        self._db.add(violation)
        self._db.commit()
        self._db.refresh(violation)
        return violation

    def get_by_id(self, violation_id: int) -> Violation | None:
        """Fetch a violation by primary key."""
        return self._db.get(Violation, violation_id)

    def list_filtered(
        self,
        *,
        status: str | None = None,
        camera_id: int | None = None,
        organization_id: int | None = None,
        include_deleted_cameras: bool = False,
        rule_type: str | None = None,
        severity: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Violation]:
        """List violations ordered newest-first with optional filters."""
        stmt = select(Violation).order_by(Violation.created_at.desc(), Violation.id.desc())
        if organization_id is not None or not include_deleted_cameras:
            stmt = stmt.join(Camera, Violation.camera_id == Camera.id)
        if organization_id is not None:
            stmt = stmt.where(Camera.organization_id == organization_id)
        if not include_deleted_cameras:
            stmt = stmt.where(Camera.deleted_at.is_(None))
        if status is not None:
            stmt = stmt.where(Violation.status == status)
        if camera_id is not None:
            stmt = stmt.where(Violation.camera_id == camera_id)
        if rule_type is not None:
            stmt = stmt.where(Violation.rule_type == rule_type)
        if severity is not None:
            stmt = stmt.where(Violation.severity == severity)
        stmt = stmt.limit(limit).offset(offset)
        return list(self._db.scalars(stmt).all())

    def save(self, violation: Violation) -> Violation:
        """Persist changes to an existing Violation record."""
        self._db.add(violation)
        self._db.commit()
        self._db.refresh(violation)
        return violation

    def get_stats(self, *, organization_id: int | None = None) -> dict[str, object]:
        """Compute aggregate counts by status, rule_type, severity, and confirmation rate."""
        total_stmt = select(func.count(Violation.id))
        status_stmt = select(Violation.status, func.count(Violation.id)).group_by(Violation.status)
        rule_stmt = select(Violation.rule_type, func.count(Violation.id)).group_by(Violation.rule_type)
        sev_stmt = select(Violation.severity, func.count(Violation.id)).group_by(Violation.severity)
        if organization_id is not None:
            total_stmt = total_stmt.join(Camera, Violation.camera_id == Camera.id).where(
                Camera.organization_id == organization_id
            )
            status_stmt = status_stmt.join(Camera, Violation.camera_id == Camera.id).where(
                Camera.organization_id == organization_id
            )
            rule_stmt = rule_stmt.join(Camera, Violation.camera_id == Camera.id).where(
                Camera.organization_id == organization_id
            )
            sev_stmt = sev_stmt.join(Camera, Violation.camera_id == Camera.id).where(
                Camera.organization_id == organization_id
            )

        total = int(self._db.scalar(total_stmt) or 0)
        status_rows = self._db.execute(status_stmt).all()
        by_status = {str(k): int(v) for k, v in status_rows}
        rule_rows = self._db.execute(rule_stmt).all()
        by_rule_type = {str(k): int(v) for k, v in rule_rows}
        sev_rows = self._db.execute(sev_stmt).all()
        by_severity = {str(k): int(v) for k, v in sev_rows}

        confirmed_count = by_status.get("confirmed", 0) + by_status.get("action_logged", 0)
        reviewed_count = confirmed_count + by_status.get("dismissed", 0)
        confirmation_rate = round(confirmed_count / reviewed_count, 4) if reviewed_count > 0 else 0.0

        return {
            "total": total,
            "by_status": by_status,
            "by_rule_type": by_rule_type,
            "by_severity": by_severity,
            "confirmation_rate": confirmation_rate,
        }
