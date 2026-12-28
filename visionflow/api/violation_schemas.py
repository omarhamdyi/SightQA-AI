"""Pydantic schemas for Violations Inbox, State Machine actions, and Audit Stats."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ViolationResponse(BaseModel):
    """Public representation of a hygiene violation record."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    camera_id: int
    job_id: int | None
    rule_type: str
    label: str
    confidence: float
    severity: str
    snapshot_path: str
    status: str
    reviewed_by: int | None
    staff_note: str | None
    manager_action: str
    created_at: datetime


class ViolationConfirmRequest(BaseModel):
    """Optional QA reviewer note when confirming a violation."""

    staff_note: str | None = Field(default=None, max_length=1000)


class ViolationDismissRequest(BaseModel):
    """Optional QA reviewer note when dismissing a false alarm."""

    staff_note: str | None = Field(default=None, max_length=1000)


class ViolationActionRequest(BaseModel):
    """Corrective/disciplinary action logged by a branch manager."""

    manager_action: Literal["verbal_warning", "written_warning", "penalty"]


class ViolationStatsResponse(BaseModel):
    """Aggregated compliance and QA review statistics."""

    total: int
    by_status: dict[str, int]
    by_rule_type: dict[str, int]
    by_severity: dict[str, int]
    confirmation_rate: float
