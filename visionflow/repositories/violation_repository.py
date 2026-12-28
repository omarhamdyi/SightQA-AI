"""SQLAlchemy repository for `violations` persistence and audit queries."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from visionflow.db.models import Violation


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
        rule_type: str | None = None,
        severity: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Violation]:
        """List violations ordered newest-first with optional filters."""
        stmt = select(Violation).order_by(Violation.created_at.desc(), Violation.id.desc())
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

    def get_stats(self) -> dict[str, object]:
        """Compute aggregate counts by status, rule_type, severity, and confirmation rate."""
        total = int(self._db.scalar(select(func.count(Violation.id))) or 0)

        status_rows = self._db.execute(
            select(Violation.status, func.count(Violation.id)).group_by(Violation.status)
        ).all()
        by_status = {str(k): int(v) for k, v in status_rows}

        rule_rows = self._db.execute(
            select(Violation.rule_type, func.count(Violation.id)).group_by(Violation.rule_type)
        ).all()
        by_rule_type = {str(k): int(v) for k, v in rule_rows}

        sev_rows = self._db.execute(
            select(Violation.severity, func.count(Violation.id)).group_by(Violation.severity)
        ).all()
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
