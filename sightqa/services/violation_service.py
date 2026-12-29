"""Business logic & state machine enforcement for hygiene violations."""

from __future__ import annotations

from fastapi import HTTPException, status

from sightqa.db.models import Violation
from sightqa.infra.rabbitmq import EventPublisher
from sightqa.infra.redis_client import InMemoryRedisStore, RedisStore
from sightqa.repositories.violation_repository import ViolationRepository


class ViolationService:
    """Enforces the Violation Lifecycle State Machine, cache invalidation, and escalation."""

    def __init__(
        self,
        repository: ViolationRepository,
        *,
        publisher: EventPublisher | None = None,
        cache: RedisStore | InMemoryRedisStore | None = None,
    ) -> None:
        self._repo = repository
        self._publisher = publisher
        self._cache = cache

    def _get_or_404(self, violation_id: int) -> Violation:
        violation = self._repo.get_by_id(violation_id)
        if violation is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Violation {violation_id} not found",
            )
        return violation

    def _invalidate_cache(self) -> None:
        if self._cache is not None:
            self._cache.delete_prefix("violations:")

    def list_violations(
        self,
        *,
        status_filter: str | None = None,
        camera_id: int | None = None,
        organization_id: int | None = None,
        include_deleted_cameras: bool = False,
        rule_type: str | None = None,
        severity: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Violation]:
        """List violations matching optional filters."""
        return self._repo.list_filtered(
            status=status_filter,
            camera_id=camera_id,
            organization_id=organization_id,
            include_deleted_cameras=include_deleted_cameras,
            rule_type=rule_type,
            severity=severity,
            limit=limit,
            offset=offset,
        )

    def get_violation(self, violation_id: int) -> Violation:
        """Return a single violation or raise 404."""
        return self._get_or_404(violation_id)

    def confirm(
        self,
        violation_id: int,
        *,
        reviewer_id: int,
        staff_note: str | None = None,
    ) -> Violation:
        """Transition `pending_review` -> `confirmed` and enqueue alert unless in shadow_mode."""
        violation = self._get_or_404(violation_id)
        if violation.status != "pending_review":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Cannot confirm violation in state '{violation.status}' (must be 'pending_review')",
            )
        violation.status = "confirmed"
        violation.reviewed_by = reviewer_id
        if staff_note is not None:
            violation.staff_note = staff_note
        saved = self._repo.save(violation)
        self._invalidate_cache()

        camera = saved.camera
        if self._publisher is not None and camera is not None and not camera.shadow_mode:
            self._publisher.publish_notification(
                {
                    "violation_id": saved.id,
                    "camera_id": saved.camera_id,
                    "organization_name": camera.organization.name if camera.organization else None,
                    "camera_name": camera.name,
                    "branch_name": camera.branch_name,
                    "alert_channel": camera.alert_channel,
                    "rule_type": saved.rule_type,
                    "label": saved.label,
                    "confidence": saved.confidence,
                    "snapshot_path": saved.snapshot_path,
                    "staff_note": saved.staff_note,
                    "detected_at": saved.created_at.isoformat() if saved.created_at else None,
                }
            )
        return saved

    def dismiss(
        self,
        violation_id: int,
        *,
        reviewer_id: int,
        staff_note: str | None = None,
    ) -> Violation:
        """Transition `pending_review` -> `dismissed`."""
        violation = self._get_or_404(violation_id)
        if violation.status != "pending_review":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Cannot dismiss violation in state '{violation.status}' (must be 'pending_review')",
            )
        violation.status = "dismissed"
        violation.reviewed_by = reviewer_id
        if staff_note is not None:
            violation.staff_note = staff_note
        saved = self._repo.save(violation)
        self._invalidate_cache()
        return saved

    def log_action(self, violation_id: int, *, manager_action: str) -> Violation:
        """Transition `confirmed` -> `action_logged`."""
        violation = self._get_or_404(violation_id)
        if violation.status != "confirmed":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Cannot log manager action in state '{violation.status}' (must be 'confirmed')",
            )
        violation.manager_action = manager_action
        violation.status = "action_logged"
        saved = self._repo.save(violation)
        self._invalidate_cache()
        return saved

    def get_stats(self, *, organization_id: int | None = None) -> dict[str, object]:
        """Return aggregated violation statistics."""
        return self._repo.get_stats(organization_id=organization_id)
