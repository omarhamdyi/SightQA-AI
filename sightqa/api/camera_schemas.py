"""Pydantic schemas for Kitchen / RTSP Camera endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from sightqa.core.security import mask_rtsp_url

SUPPORTED_HYGIENE_RULES = {"no_gloves"}


def _validate_rules(rules: list[str]) -> list[str]:
    if not rules:
        raise ValueError("rules_enabled must contain at least one supported rule")
    invalid = [r for r in rules if r not in SUPPORTED_HYGIENE_RULES]
    if invalid:
        raise ValueError(f"Unsupported hygiene rules: {invalid}. Allowed: {sorted(SUPPORTED_HYGIENE_RULES)}")
    return list(dict.fromkeys(rules))


class CameraCreate(BaseModel):
    """Payload to register a kitchen RTSP camera."""

    name: str = Field(..., min_length=1, max_length=120)
    branch_name: str = Field(..., min_length=1, max_length=120)
    rtsp_url: str = Field(..., min_length=5, max_length=500)
    alert_channel: str | None = Field(default=None, max_length=500)
    rules_enabled: list[str] = Field(default_factory=lambda: ["no_gloves"])
    is_active: bool = True
    shadow_mode: bool = False

    @field_validator("rules_enabled")
    @classmethod
    def check_rules(cls, value: list[str]) -> list[str]:
        return _validate_rules(value)


class CameraUpdate(BaseModel):
    """Partial update payload for toggling camera state, rules, or shadow mode."""

    name: str | None = Field(default=None, min_length=1, max_length=120)
    branch_name: str | None = Field(default=None, min_length=1, max_length=120)
    rtsp_url: str | None = Field(default=None, min_length=5, max_length=500)
    alert_channel: str | None = Field(default=None, max_length=500)
    rules_enabled: list[str] | None = None
    is_active: bool | None = None
    shadow_mode: bool | None = None

    @field_validator("rules_enabled")
    @classmethod
    def check_rules(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return _validate_rules(value)


class CameraResponse(BaseModel):
    """Public camera representation with masked RTSP credentials."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    branch_name: str
    rtsp_url: str
    alert_channel: str | None = None
    rules_enabled: list[str]
    is_active: bool
    shadow_mode: bool
    deleted_at: datetime | None = None
    created_at: datetime

    @field_validator("rtsp_url", mode="before")
    @classmethod
    def mask_credentials(cls, value: Any) -> str:
        return mask_rtsp_url(str(value))
